import { z } from "zod";

export const sourceUrlField = z.url({ protocol: /^https?$/ }).max(2000);

export type ViewerLike =
  | {
      source?: string;
      delegate?: string;
      isOwner?: boolean;
      onBehalfOf?: unknown;
    }
  | null
  | undefined;

export interface EditionItemInput {
  tag: string;
  title: string;
  sourceName: string;
  sourceUrl: string;
  publishedAt: string;
  summary: string;
  selectionReason: string;
}

export interface EditionInput {
  editionId: string;
  date: string;
  slot: "morning" | "evening";
  title: string;
  items: EditionItemInput[];
}

export function isOwnerAgentViewer(viewer: ViewerLike): boolean {
  return (
    viewer != null &&
    viewer.source === "local" &&
    (viewer.delegate === "agent" || viewer.delegate === "schedule") &&
    viewer.isOwner === true &&
    !viewer.onBehalfOf
  );
}

export function canonicalEditionJson(input: EditionInput): string {
  return JSON.stringify({
    editionId: input.editionId,
    date: input.date,
    slot: input.slot,
    title: input.title,
    items: input.items.map((item) => ({
      tag: item.tag,
      title: item.title,
      sourceName: item.sourceName,
      sourceUrl: item.sourceUrl,
      publishedAt: item.publishedAt,
      summary: item.summary,
      selectionReason: item.selectionReason,
    })),
  });
}

export async function contentHashOf(input: EditionInput): Promise<string> {
  const bytes = new TextEncoder().encode(canonicalEditionJson(input));
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

export type RegistrationDecision =
  | { kind: "create" }
  | { kind: "existing" }
  | { kind: "resume" }
  | { kind: "conflict" };

export function registrationDecision(
  existing: { contentHash: string; status: string } | undefined,
  contentHash: string,
): RegistrationDecision {
  if (!existing) return { kind: "create" };
  if (existing.contentHash !== contentHash) return { kind: "conflict" };
  return existing.status === "published" ? { kind: "existing" } : { kind: "resume" };
}
