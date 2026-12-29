import policy from "../../contracts/project-files.json";

export function classify(path: string): string {
  const name = path.split("/").pop()!.toLowerCase();
  for (const [category, names] of Object.entries(policy.names))
    if (names.includes(name)) return category;
  const ext = name.slice(name.lastIndexOf(".") + 1);
  return name.includes(".") && Object.hasOwn(policy.extensions, ext)
    ? policy.extensions[ext as keyof typeof policy.extensions]
    : "unsupported";
}

export const fileLabels: Record<string, string> = {
  ...policy.textLanguages,
  python: "Python",
  javascript: "JavaScript",
  typescript: "TypeScript",
  tsx: "TSX",
  document: "项目说明",
  dependency: "依赖清单",
  deployment: "部署配置",
  unsupported: "不支持",
};

const generatedName = new RegExp(policy.generatedName);
const privateName = new RegExp(policy.privateName);
export type LocalEntry = {
  path: string;
  size: number;
  category: string;
  file?: File;
  reason?: string;
};
export function selectFiles(files: File[]): LocalEntry[] {
  const root = files[0]?.webkitRelativePath.split("/")[0];
  const seen = new Set<string>();
  const entries = files.map((file) => {
    const [folder, ...pieces] = file.webkitRelativePath.split("/");
    const path = pieces.join("/").replaceAll("\\", "/").normalize("NFC");
    if (
      !folder ||
      folder !== root ||
      Array.from(path).length > 640 ||
      seen.has(path) ||
      path.split("/").some((p) => !p || /[. ]$|[:\p{C}\p{Zl}\p{Zp}]/u.test(p))
    )
      throw new Error("path");
    seen.add(path);
    const parts = [folder.toLowerCase(), ...path.toLowerCase().split("/")];
    const name = parts.pop()!;
    const category = classify(path);
    const reason = parts.some((d) => policy.ignoreDirs.includes(d))
      ? "ignored"
      : parts.some((d) => policy.privateDirs.includes(d)) ||
          privateName.test(name)
        ? "private"
        : generatedName.test(name)
          ? "generated"
          : category === "unsupported"
            ? "unsupported"
            : undefined;
    return {
      path,
      size: file.size,
      category,
      reason,
      file: reason ? undefined : file,
    };
  });
  for (const path of seen) {
    let i = path.indexOf("/");
    while (i >= 0) {
      if (seen.has(path.slice(0, i))) throw new Error("path");
      i = path.indexOf("/", i + 1);
    }
  }
  checkSizes(entries.filter((e) => e.file).map((e) => e.size));
  return entries;
}
export const reasonLabels: Record<string, string> = {
  credential: "疑似连接凭据，已隔离",
  password: "疑似口令，已隔离",
  private_key: "疑似私钥，已隔离",
  token: "疑似密钥或令牌，已隔离",
  generated: "已排除生成文件",
  ignored: "排除目录",
  private: "私密文件",
  invalid_utf8: "无法按 UTF-8 解码，已排除",
  unsupported: "不支持",
};

export function checkSizes(sizes: number[]) {
  if (sizes.length > policy.limits.count) throw new Error("file_count");
  if (sizes.some((n) => n > policy.limits.fileBytes))
    throw new Error("file_size");
  if (sizes.reduce((a, b) => a + b, 0) > policy.limits.totalBytes)
    throw new Error("total_size");
}
export const importErrors: Record<string, string> = {
  zip_error:
    "ZIP 预检未通过，请检查根目录、文件完整性和压缩方式，移除链接、加密文件及嵌套归档。",
  file_count: "文件数量超过 1,000 个。",
  file_size: "单个文件超过 2 MiB。",
  total_size: "项目总大小超过 32 MiB。",
  path: "项目路径无效或重名，请检查目录后重选。",
};
