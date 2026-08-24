import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

import openapiTS, { astToString } from "openapi-typescript";

const schemaUrl = new URL("../../../services/api/openapi.json", import.meta.url);
const outputUrl = new URL("../src/generated/schema.ts", import.meta.url);
const generatedHeader =
  "// Generated from services/api/openapi.json. Do not edit by hand.\n\n";

const ast = await openapiTS(schemaUrl, {
  alphabetize: true,
  silent: true,
});
const generated = `${generatedHeader}${astToString(ast)}`;

if (process.argv.includes("--check")) {
  let current;
  try {
    current = await readFile(outputUrl, "utf8");
  } catch {
    current = null;
  }
  if (current !== generated) {
    process.stderr.write(
      "Generated API types are stale. Run `pnpm --filter @ai-travel/api-client generate`.\n",
    );
    process.exitCode = 1;
  }
} else {
  await mkdir(dirname(fileURLToPath(outputUrl)), { recursive: true });
  await writeFile(outputUrl, generated, "utf8");
}
