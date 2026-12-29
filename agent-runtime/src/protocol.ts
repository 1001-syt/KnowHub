import { z } from "zod";

const id = z.string().regex(/^[A-Za-z0-9._:-]{1,128}$/);
const text = z.string().min(1);
const envelope = { version: z.literal("1"), run_id: id, attempt_id: id };
const query = z.string().min(1).max(256);
const line = z.int().positive().max(2147483647);
const day = z.union([z.literal(""), z.iso.date()]);
const args = z.discriminatedUnion("name", [
  z.strictObject({
    name: z.literal("query_relations"),
    kind: z.enum([
      "import",
      "reference",
      "call",
      "route",
      "model",
      "uncertain",
    ]),
    query: z.string().max(256),
  }),
  z.strictObject({
    name: z.literal("browse_directory"),
    directory: z.string().max(1024),
  }),
  z.strictObject({ name: z.literal("find_definition"), symbol: query }),
  z.strictObject({ name: z.literal("search_source"), query }),
  z
    .strictObject({
      name: z.literal("query_development"),
      source_id: z.int().min(0).max(2147483647),
      kind: z.enum(["commit", "issue", "request", "all"]),
      state: z.enum(["open", "closed", "merged", "committed", "all"]),
      since: day,
      until: day,
    })
    .refine((v) => !v.until || v.since <= v.until),
  z
    .strictObject({
      name: z.literal("read_lines"),
      locator: id,
      first: line,
      last: line,
    })
    .refine((v) => v.last >= v.first && v.last - v.first < 60),
  z.strictObject({ name: z.literal("search_project_documents"), query: text }),
  z.strictObject({ name: z.literal("read_document_sections"), section_id: id }),
]);

const span = z.strictObject({
  first: line,
  last: line,
  unread: z.array(z.tuple([line, line])).max(50),
});
function validSpan(v: {
  first: number;
  last: number;
  span?: z.infer<typeof span>;
  id?: string;
}) {
  if (v.first > v.last) return false;
  if (!v.span) return true;
  const { first, last, unread } = v.span;
  if (
    first > v.first ||
    last < v.last ||
    (!v.id && (first !== v.first || last !== v.last))
  )
    return false;
  let cursor = first;
  for (const [a, b] of unread) {
    if (
      a < cursor ||
      a > b ||
      b > last ||
      (v.id && a <= v.last && b >= v.first)
    )
      return false;
    cursor = b + 1;
  }
  return true;
}
const location = {
  basis: z.literal("text").nullish(),
  span: span.optional(),
  path: text,
  locator: id,
  first: line,
  last: line,
  symbol: z.string().nullish(),
};
const sourceRow = z.union([
  z.strictObject({ id, source_id: line, text: z.string().max(4000) }),
  z.strictObject({ path: text }),
  z.strictObject(location).refine(validSpan),
  z
    .strictObject({ ...location, id, text: z.string() })
    .refine(
      (v) =>
        validSpan(v) &&
        v.last - v.first < 60 &&
        new TextEncoder().encode(v.text).length <= 16384,
    ),
]);

const message = z.discriminatedUnion("kind", [
  z.strictObject({
    ...envelope,
    kind: z.literal("source_result"),
    request_id: id,
    rows: z.array(sourceRow).max(50),
  }),
  z.strictObject({
    ...envelope,
    kind: z.literal("run"),
    user_id: id,
    project_id: id,
    conversation_id: id,
    revision: id,
    question: text,
  }),
  z.strictObject({
    ...envelope,
    kind: z.literal("attempt"),
    state: z.enum(["started", "completed", "failed", "cancelled"]),
  }),
  z.strictObject({
    ...envelope,
    kind: z.literal("evidence"),
    evidence_id: id,
    document_version: id,
    block_id: id,
    text,
  }),
  z.strictObject({
    ...envelope,
    kind: z.literal("tool"),
    request_id: id,
    args,
  }),
  z.strictObject({
    ...envelope,
    kind: z.literal("event"),
    sequence: z.int().positive(),
    event: z.enum(["status", "delta", "final"]),
    text,
  }),
  z.strictObject({
    ...envelope,
    kind: z.literal("error"),
    code: z.enum([
      "timeout",
      "rate_limit",
      "auth",
      "network",
      "invalid",
      "internal",
    ]),
    retryable: z.boolean(),
  }),
  z.strictObject({
    ...envelope,
    kind: z.literal("cancel"),
    reason: z.enum(["user", "access_revoked", "revision_changed", "timeout"]),
  }),
]);

export type Message = z.infer<typeof message>;

export function parseMessage(bytes: Uint8Array): Message {
  if (bytes.byteLength > 65536) throw new Error("message exceeds 64 KiB");
  const value = new TextDecoder("utf-8", {
    fatal: true,
    ignoreBOM: true,
  }).decode(bytes);
  return message.parse(JSON.parse(value));
}
