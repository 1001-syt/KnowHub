import {
  closeSync,
  existsSync,
  mkdirSync,
  openSync,
  readFileSync,
  renameSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { dirname } from "node:path";

// Integer micro-yuan. Charge all input at the peak cache-miss rate.
function amount(value) {
  if (!Number.isSafeInteger(value) || value < 0) throw Error("invalid amount");
  return value;
}
export const price = (input, output, inRate = 2, outRate = 8) =>
  amount(amount(input) * amount(inRate) + amount(output) * amount(outRate));
export class Budget {
  constructor(path, limit = 30000000) {
    this.path = path;
    this.limit = Math.min(amount(limit), 30000000);
  }
  update(fn) {
    const path = this.path;
    mkdirSync(dirname(path), { recursive: true });
    const lock = openSync(path + ".lock", "wx");
    try {
      const records = existsSync(path)
        ? JSON.parse(readFileSync(path, "utf8"))
        : [];
      const used = records.reduce(
        (sum, r) => amount(sum + amount(r.charged ?? r.hold)),
        0,
      );
      fn(records, used);
      writeFileSync(path + ".tmp", JSON.stringify(records, null, 2) + "\n", {
        flush: true,
      });
      renameSync(path + ".tmp", path);
    } finally {
      closeSync(lock);
      unlinkSync(path + ".lock");
    }
  }
  async call(id, hold, send) {
    this.update((records, used) => {
      if (!amount(hold) || used + hold > this.limit) throw Error("budget");
      if (records.some((r) => r.id === id)) throw Error("duplicate");
      records.push({ id, hold, time: new Date().toISOString() });
    });
    return send();
  }
  settle(id, charged, usage) {
    this.update((records) => {
      const r = records.find((r) => r.id === id);
      if (!r || r.charged !== undefined || amount(charged) > r.hold)
        throw Error("invalid settlement");
      r.charged = charged;
      if (usage)
        r.tokens = { input: amount(usage.input), output: amount(usage.output) };
    });
  }
}
