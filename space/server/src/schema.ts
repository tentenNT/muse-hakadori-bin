import { integer, sqliteTable, text, uniqueIndex } from "drizzle-orm/sqlite-core";

export const editions = sqliteTable("editions", {
  id: text("id").primaryKey(),
  contentHash: text("content_hash").notNull(),
  date: text("date").notNull(),
  slot: text("slot", { enum: ["morning", "evening"] }).notNull(),
  title: text("title").notNull(),
  status: text("status", { enum: ["registering", "published"] })
    .notNull()
    .default("registering"),
  createdAt: integer("created_at", { mode: "timestamp_ms" })
    .notNull()
    .$defaultFn(() => new Date()),
  publishedAt: integer("published_at", { mode: "timestamp_ms" }),
});

export const editionItems = sqliteTable(
  "edition_items",
  {
    id: integer("id").primaryKey({ autoIncrement: true }),
    editionId: text("edition_id").notNull(),
    position: integer("position").notNull(),
    tag: text("tag").notNull().default(""),
    title: text("title").notNull(),
    sourceName: text("source_name").notNull().default(""),
    sourceUrl: text("source_url").notNull(),
    publishedAt: text("published_at").notNull().default(""),
    summary: text("summary").notNull().default(""),
    selectionReason: text("selection_reason").notNull().default(""),
  },
  (table) => [
    uniqueIndex("edition_items_edition_position_unique").on(
      table.editionId,
      table.position,
    ),
  ],
);
