// Runs the compiled brand.js, as the index, consent and connect pages inline it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const code = readFileSync(new URL("../../src/seb_now/templates/brand.js", import.meta.url), "utf8");
const { brandOf, brandFields, applyBrand } = vm.runInNewContext(
  `${code}\n;({ brandOf, brandFields, applyBrand })`,
  { document: null },
);

const plain = (x) => JSON.parse(JSON.stringify(x));

const SEB = { site_id: "s1", name: "seb.now", hosts: ["seb.now", "www.seb.now"] };
const OPENFEED = { site_id: "s2", name: "openfeed.dev", hosts: ["openfeed.dev"] };
const BRANDS = { fallback: OPENFEED, sites: [SEB, OPENFEED] };

// Just enough of an element and a document for applyBrand: attributes,
// textContent, and querySelectorAll on `[attribute]` selectors.
function element(attributes) {
  return {
    attributes: { ...attributes },
    textContent: "",
    getAttribute(name) { return this.attributes[name] ?? null; },
    setAttribute(name, value) { this.attributes[name] = value; },
  };
}

function page(elements) {
  const attributeOf = (selector) => selector.match(/^\[([a-z-]+)\]$/)?.[1];
  return {
    querySelectorAll: (selector) => elements.filter((el) => attributeOf(selector) in el.attributes),
    querySelector: (selector) => elements.find((el) => selector === 'link[rel="manifest"]' && el.attributes.rel === "manifest") ?? null,
  };
}

test("a host names its site, a www. host its bare host's, any other host the default", () => {
  assert.equal(brandOf(BRANDS, "seb.now").name, "seb.now");
  assert.equal(brandOf(BRANDS, "www.seb.now").name, "seb.now");
  assert.equal(brandOf(BRANDS, "www.openfeed.dev").name, "openfeed.dev");
  assert.equal(brandOf(BRANDS, "localhost").name, "openfeed.dev");
});

test("the wordmark splits the name at its last dot, and keeps a dotless name whole", () => {
  assert.deepEqual(plain(brandFields(OPENFEED)), { name: "openfeed.dev", head: "openfeed", tail: "dev" });
  assert.deepEqual(plain(brandFields({ ...SEB, name: "a.b.c" })), { name: "a.b.c", head: "a.b", tail: "c" });
  assert.deepEqual(plain(brandFields({ ...SEB, name: "openfeed" })), { name: "openfeed", head: "openfeed", tail: "" });
  assert.deepEqual(plain(brandFields({ ...SEB, name: ".dev" })), { name: ".dev", head: ".dev", tail: "" });
});

test("every marked slot takes the site's name, and the manifest link the site's own", () => {
  const title = element({ "data-brand-template": "Connect an app — {name}" });
  const head = element({ "data-brand": "head" });
  const tail = element({ "data-brand": "tail" });
  const unknown = element({ "data-brand": "constructor" });
  const meta = element({ "data-brand-content": "name", content: "openfeed.dev" });
  const svg = element({ "data-brand-label": "name", "aria-label": "openfeed.dev" });
  const manifest = element({ rel: "manifest", href: "/manifest.json" });
  applyBrand(SEB, page([title, head, tail, unknown, meta, svg, manifest]));
  assert.equal(title.textContent, "Connect an app — seb.now");
  assert.equal(head.textContent, "seb");
  assert.equal(tail.textContent, "now");
  assert.equal(unknown.textContent, "");
  assert.equal(meta.attributes.content, "seb.now");
  assert.equal(svg.attributes["aria-label"], "seb.now");
  assert.equal(manifest.attributes.href, "/manifests/s1.json");
});

test("a host no site serves keeps the default's manifest", () => {
  const manifest = element({ rel: "manifest", href: "/manifest.json" });
  applyBrand({ site_id: "", name: "localhost", hosts: ["localhost"] }, page([manifest]));
  assert.equal(manifest.attributes.href, "/manifest.json");
});

test("a name is put in literally, never read as a replacement pattern", () => {
  const title = element({ "data-brand-template": "{name}" });
  applyBrand({ site_id: "x", name: "$&.dev", hosts: ["x.test"] }, page([title]));
  assert.equal(title.textContent, "$&.dev");
});

test("the wordmark's dot shows only when the name has a part after it", () => {
  const dot = element({ "data-brand-shown": "tail", display: "inline" });
  applyBrand({ site_id: "x", name: "plain", hosts: ["x.test"] }, page([dot]));
  assert.equal(dot.attributes.display, "none");
  applyBrand(SEB, page([dot]));
  assert.equal(dot.attributes.display, "inline");
});
