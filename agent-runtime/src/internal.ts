import {
  createHmac,
  timingSafeEqual,
  createDecipheriv,
  createCipheriv,
  randomBytes,
} from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { z } from "zod";

const id = z.string().regex(/^[A-Za-z0-9._:-]{1,128}$/);
const scope = z.strictObject({
  run_id: id,
  attempt_id: id,
  user_id: id,
  project_id: id,
  revision: id,
});
const claims = z.strictObject({
  scope,
  path: z.string(),
  issued: z.number().int(),
  nonce: z.string().regex(/^[a-f0-9]{32}$/),
});
const consumed = new Map<string, number>();

function key(name: string) {
  const value = process.env[name] ?? "";
  if (!/^[a-fA-F0-9]{64}$/.test(value)) throw Error("unavailable");
  return Buffer.from(value, "hex");
}

export function authenticate(raw: Buffer, path: string) {
  const { token, data } = z
    .strictObject({ token: z.string().max(4096), data: z.string() })
    .parse(JSON.parse(raw.toString()));
  if (!/^[\w-]+\.[0-9a-f]{64}$/.test(token)) throw Error();
  const [body, sig] = token.split(".");
  const mac = createHmac("sha256", key("KH_EXECUTION_KEY"))
    .update(body)
    .digest();
  if (!timingSafeEqual(mac, Buffer.from(sig, "hex"))) throw Error();
  const c = claims.parse(JSON.parse(Buffer.from(body, "base64url").toString()));
  const now = Math.floor(Date.now() / 1000);
  if (c.path !== path || c.issued > now + 3 || c.issued + 60 <= now)
    throw Error();
  const bytes = Buffer.from(data, "base64");
  const secret = key("KH_SERVICE_KEY");
  const dec = createDecipheriv("aes-256-gcm", secret, bytes.subarray(0, 12));
  dec.setAAD(Buffer.from("request:" + path + ":" + token));
  dec.setAuthTag(bytes.subarray(-16));
  const plain = Buffer.concat([
    dec.update(bytes.subarray(12, -16)),
    dec.final(),
  ]);
  const message = z
    .strictObject({ scope, payload: z.record(z.string(), z.unknown()) })
    .parse(JSON.parse(plain.toString()));
  if (!isDeepStrictEqual(c.scope, message.scope)) throw Error();
  for (const [nonce, end] of consumed) if (end <= now) consumed.delete(nonce);
  if (consumed.has(c.nonce)) throw Error();
  consumed.set(c.nonce, c.issued + 60);
  return {
    scope: c.scope,
    payload: message.payload,
    reply(result: unknown) {
      const iv = randomBytes(12);
      const enc = createCipheriv("aes-256-gcm", secret, iv);
      enc.setAAD(Buffer.from("response:" + path + ":" + token));
      return Buffer.concat([
        iv,
        enc.update(JSON.stringify(result)),
        enc.final(),
        enc.getAuthTag(),
      ]).toString("base64");
    },
  };
}
