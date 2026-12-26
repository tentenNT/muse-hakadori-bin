import { defineAction, z, type Ctx } from "@hatch/space-sdk";
import { asc, desc, eq } from "drizzle-orm";
import {
  contentHashOf,
  isOwnerAgentViewer,
  registrationDecision,
  sourceUrlField,
  type EditionInput,
} from "./domain";
import * as schema from "./schema";

type EditionRow = typeof schema.editions.$inferSelect;
type ItemRow = typeof schema.editionItems.$inferSelect;

const itemInput = z.object({
  tag: z.string().max(40).default(""),
  title: z.string().min(1).max(300),
  sourceName: z.string().max(120).default(""),
  sourceUrl: sourceUrlField,
  publishedAt: z.string().max(80).default(""),
  summary: z.string().max(1000).default(""),
  selectionReason: z.string().max(1000).default(""),
});

const itemOut = itemInput.extend({ position: z.number() });
const editionOut = z.object({
  editionId: z.string(),
  contentHash: z.string(),
  date: z.string(),
  slot: z.enum(["morning", "evening"]),
  title: z.string(),
  publishedAt: z.string().nullable(),
  items: z.array(itemOut),
});

function toEdition(row: EditionRow, items: ItemRow[]): z.infer<typeof editionOut> {
  return {
    editionId: row.id,
    contentHash: row.contentHash,
    date: row.date,
    slot: row.slot,
    title: row.title,
    publishedAt: row.publishedAt?.toISOString() ?? null,
    items: items.map((item) => ({
      position: item.position,
      tag: item.tag,
      title: item.title,
      sourceName: item.sourceName,
      sourceUrl: item.sourceUrl,
      publishedAt: item.publishedAt,
      summary: item.summary,
      selectionReason: item.selectionReason,
    })),
  };
}

async function loadEdition(ctx: Ctx, editionId: string) {
  const db = ctx.db<typeof schema>();
  const [row] = await db
    .select()
    .from(schema.editions)
    .where(eq(schema.editions.id, editionId))
    .limit(1);
  if (!row) return undefined;
  const items = await db
    .select()
    .from(schema.editionItems)
    .where(eq(schema.editionItems.editionId, editionId))
    .orderBy(asc(schema.editionItems.position));
  return { row, items };
}

async function publishEdition(ctx: Ctx, input: EditionInput): Promise<void> {
  const db = ctx.db<typeof schema>();
  if (input.items.length > 0) {
    await db
      .insert(schema.editionItems)
      .values(
        input.items.map((item, position) => ({
          editionId: input.editionId,
          position,
          ...item,
        })),
      )
      .onConflictDoNothing({
        target: [schema.editionItems.editionId, schema.editionItems.position],
      });
  }
  await db
    .update(schema.editions)
    .set({ status: "published", publishedAt: new Date() })
    .where(eq(schema.editions.id, input.editionId));
}

export const Actions = {
  listeditions: defineAction({
    description: "公開済みの版を新しい順に返す。各版の掲載項目も含む。",
    request: z.object({
      limit: z.number().int().positive().max(60).default(30),
    }),
    response: z.object({ editions: z.array(editionOut) }),
    async handler(ctx, args) {
      const db = ctx.db<typeof schema>();
      const rows = await db
        .select()
        .from(schema.editions)
        .where(eq(schema.editions.status, "published"))
        .orderBy(desc(schema.editions.date), desc(schema.editions.createdAt))
        .limit(args.limit);
      const editions = [];
      for (const row of rows) {
        const loaded = await loadEdition(ctx, row.id);
        if (loaded) editions.push(toEdition(loaded.row, loaded.items));
      }
      return { editions };
    },
  }),

  getedition: defineAction({
    description: "版IDを指定して公開済みの版を1件返す。無ければ edition: null。",
    request: z.object({ editionId: z.string().min(1).max(120) }),
    response: z.object({ edition: editionOut.nullable() }),
    async handler(ctx, args) {
      const loaded = await loadEdition(ctx, args.editionId);
      if (!loaded || loaded.row.status !== "published") return { edition: null };
      return { edition: toEdition(loaded.row, loaded.items) };
    },
  }),

  registeredition: defineAction({
    description:
      "版を登録する（所有者側のエージェント経由だけ）。contentHash は版ID・日付・朝夕・題名・掲載項目の正規化JSONのSHA-256で、サーバーが再計算して照合する。同じ版ID・同じ内容の再登録は既存版を返し、異なる内容は上書きせずエラーにする。登録途中で止まった版は同じ内容の再登録で掲載項目を補って公開する。",
    request: z.object({
      editionId: z.string().min(1).max(120),
      contentHash: z.string().regex(/^[0-9a-f]{64}$/),
      date: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
      slot: z.enum(["morning", "evening"]),
      title: z.string().min(1).max(200),
      items: z.array(itemInput).max(30),
    }),
    response: z.object({
      ok: z.literal(true),
      editionId: z.string(),
      created: z.boolean(),
      resumed: z.boolean(),
    }),
    async handler(ctx, args) {
      if (!isOwnerAgentViewer(ctx.viewer)) {
        throw new Error("この操作は所有者側のエージェント経由でだけできます。");
      }
      const input: EditionInput = {
        editionId: args.editionId,
        date: args.date,
        slot: args.slot,
        title: args.title,
        items: args.items,
      };
      const computedHash = await contentHashOf(input);
      if (computedHash !== args.contentHash) {
        throw new Error("contentHash が版の内容と一致しません。");
      }

      const db = ctx.db<typeof schema>();
      const inserted = await db
        .insert(schema.editions)
        .values({
          id: input.editionId,
          contentHash: args.contentHash,
          date: input.date,
          slot: input.slot,
          title: input.title,
          status: "registering",
        })
        .onConflictDoNothing({ target: schema.editions.id })
        .returning({ id: schema.editions.id });

      const loaded = await loadEdition(ctx, input.editionId);
      if (!loaded) throw new Error("版登録に失敗しました。");
      const decision = registrationDecision(loaded.row, args.contentHash);
      if (decision.kind === "conflict") {
        throw new Error("同じ版IDで異なる内容の版は登録できません。");
      }
      if (decision.kind === "existing") {
        return {
          ok: true as const,
          editionId: input.editionId,
          created: false,
          resumed: false,
        };
      }

      await publishEdition(ctx, input);
      ctx.invalidateQueries();
      return {
        ok: true as const,
        editionId: input.editionId,
        created: inserted.length > 0,
        resumed: decision.kind === "resume" && inserted.length === 0,
      };
    },
  }),
};
