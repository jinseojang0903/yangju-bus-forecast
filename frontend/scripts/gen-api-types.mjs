/**
 * docs/openapi.json 의 components.schemas 에서 TypeScript 타입을 결정론적으로 생성한다.
 * 실행: cd frontend && npm run gen:api-types
 */
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const openapiPath = resolve(here, "../../docs/openapi.json");
const outputPath = resolve(here, "../src/api/generated.ts");

const spec = JSON.parse(readFileSync(openapiPath, "utf8"));
const schemas = spec.components?.schemas ?? {};

function refName(ref) {
  const prefix = "#/components/schemas/";
  if (!ref.startsWith(prefix)) {
    throw new Error(`Unsupported $ref: ${ref}`);
  }
  return ref.slice(prefix.length);
}

function renderLiteral(value) {
  return JSON.stringify(value);
}

function renderType(schema, indent = "") {
  if (!schema || typeof schema !== "object") return "unknown";
  if (schema.$ref) return refName(schema.$ref);
  if (Object.hasOwn(schema, "const")) return renderLiteral(schema.const);
  if (Array.isArray(schema.enum)) {
    return schema.enum.map(renderLiteral).join(" | ");
  }
  if (Array.isArray(schema.anyOf)) {
    return schema.anyOf.map((s) => renderType(s, indent)).join(" | ");
  }
  if (Array.isArray(schema.oneOf)) {
    return schema.oneOf.map((s) => renderType(s, indent)).join(" | ");
  }
  if (Array.isArray(schema.allOf)) {
    return schema.allOf.map((s) => renderType(s, indent)).join(" & ");
  }

  switch (schema.type) {
    case "string":
      return "string";
    case "integer":
    case "number":
      return "number";
    case "boolean":
      return "boolean";
    case "null":
      return "null";
    case "array": {
      const inner = renderType(schema.items, indent);
      const needsParens = inner.includes(" | ") || inner.includes(" & ");
      return needsParens ? `(${inner})[]` : `${inner}[]`;
    }
    case "object": {
      const props = schema.properties;
      if (!props || Object.keys(props).length === 0) {
        if (schema.additionalProperties && typeof schema.additionalProperties === "object") {
          return `Record<string, ${renderType(schema.additionalProperties, indent)}>`;
        }
        return "Record<string, unknown>";
      }
      const required = new Set(schema.required ?? []);
      const childIndent = `${indent}  `;
      const lines = Object.keys(props)
        .sort()
        .map((key) => {
          const propSchema = props[key];
          const opt = required.has(key) ? "" : "?";
          const propName = /^[A-Za-z_$][A-Za-z0-9_$]*$/.test(key) ? key : JSON.stringify(key);
          return `${childIndent}${propName}${opt}: ${renderType(propSchema, childIndent)};`;
        });
      return `{\n${lines.join("\n")}\n${indent}}`;
    }
    default:
      return "unknown";
  }
}

const header = [
  "// AUTO-GENERATED FILE — DO NOT EDIT DIRECTLY.",
  "// Source: docs/openapi.json (run `npm run gen:api-types` to regenerate).",
  "",
];

const blocks = Object.keys(schemas)
  .sort()
  .map((name) => {
    const schema = schemas[name];
    if (schema.type === "object" && schema.properties) {
      return `export interface ${name} ${renderType(schema, "")}`;
    }
    return `export type ${name} = ${renderType(schema, "")};`;
  });

const output = `${header.join("\n")}${blocks.join("\n\n")}\n`;
writeFileSync(outputPath, output, "utf8");
console.log(`Generated ${Object.keys(schemas).length} schemas -> src/api/generated.ts`);
