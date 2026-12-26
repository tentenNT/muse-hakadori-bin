import { describe, expect, test } from "bun:test";
import {
  canonicalEditionJson,
  contentHashOf,
  isOwnerAgentViewer,
  registrationDecision,
  sourceUrlField,
  type EditionInput,
} from "./domain";

const edition: EditionInput = {
  editionId: "2026-12-27-morning",
  date: "2026-12-27",
  slot: "morning",
  title: "朝刊",
  items: [
    {
      tag: "AI・開発",
      title: "記事",
      sourceName: "媒体",
      sourceUrl: "https://example.com/article",
      publishedAt: "2026-12-27T00:00:00Z",
      summary: "要約",
      selectionReason: "理由",
    },
  ],
};

describe("isOwnerAgentViewer", () => {
  test("所有者側エージェントだけを許可する", () => {
    expect(
      isOwnerAgentViewer({ source: "local", delegate: "agent", isOwner: true }),
    ).toBe(true);
    expect(
      isOwnerAgentViewer({ source: "local", delegate: "schedule", isOwner: true }),
    ).toBe(true);
    expect(isOwnerAgentViewer({ source: "local", isOwner: true })).toBe(false);
    expect(
      isOwnerAgentViewer({
        source: "local",
        delegate: "agent",
        isOwner: true,
        onBehalfOf: { museId: "peer" },
      }),
    ).toBe(false);
    expect(
      isOwnerAgentViewer({ source: "peer", delegate: "agent", isOwner: false }),
    ).toBe(false);
  });
});

describe("contentHashOf", () => {
  test("同じ内容では同じハッシュになる", async () => {
    expect(await contentHashOf(edition)).toBe(await contentHashOf({ ...edition }));
    expect(await contentHashOf(edition)).toMatch(/^[0-9a-f]{64}$/);
  });

  test("掲載項目が変わるとハッシュが変わる", async () => {
    const changed = {
      ...edition,
      items: [{ ...edition.items[0]!, title: "別の記事" }],
    };
    expect(await contentHashOf(changed)).not.toBe(await contentHashOf(edition));
  });

  test("正規化JSONはキー順を固定する", () => {
    expect(canonicalEditionJson(edition)).toStartWith(
      '{"editionId":"2026-12-27-morning","date":"2026-12-27"',
    );
  });
});

describe("sourceUrlField", () => {
  test("HTTPとHTTPSだけを許可する", () => {
    expect(sourceUrlField.safeParse("https://example.com/article").success).toBe(true);
    expect(sourceUrlField.safeParse("http://example.com/article").success).toBe(true);
    expect(sourceUrlField.safeParse("javascript:alert(1)").success).toBe(false);
    expect(sourceUrlField.safeParse("data:text/html,hello").success).toBe(false);
    expect(sourceUrlField.safeParse("file:///tmp/article").success).toBe(false);
    expect(sourceUrlField.safeParse("ftp://example.com/article").success).toBe(false);
  });
});

describe("registrationDecision", () => {
  test("新規・既存・再開・競合を分ける", () => {
    expect(registrationDecision(undefined, "hash-a")).toEqual({ kind: "create" });
    expect(
      registrationDecision({ contentHash: "hash-a", status: "published" }, "hash-a"),
    ).toEqual({ kind: "existing" });
    expect(
      registrationDecision({ contentHash: "hash-a", status: "registering" }, "hash-a"),
    ).toEqual({ kind: "resume" });
    expect(
      registrationDecision({ contentHash: "hash-a", status: "published" }, "hash-b"),
    ).toEqual({ kind: "conflict" });
  });
});
