// Which site this page is on, and its name on the page (src/seb_now/brand.py).
// The build fills every page with its default site; this puts the site of the
// host the page was opened on in its place, from the `data-brand*` attributes
// that mark where the name goes. It runs before the page is shown (the body is
// hidden until the script marks the page unframed), so the default never
// flashes on another site's host. Self-contained: the consent and connect
// pages inline it without the prelude.

// `accounts`: the site opens real accounts (sign-in), true for a site no one
// owns (openfeed.dev); an owned site (seb.now) is its owner's and offers none.
interface Brand { readonly site_id: string; readonly name: string; readonly hosts: readonly string[]; readonly accounts: boolean }
interface Brands { readonly fallback: Brand; readonly sites: readonly Brand[] }
type BrandField = "name" | "head" | "tail";
type BrandFields = Readonly<Record<BrandField, string>>;

// One way a page marks a slot: the attribute, and how its value and the
// site's fields fill the element.
interface BrandBinding {
  readonly selector: string;
  readonly attribute: string;
  readonly fill: (element: Element, value: string, fields: BrandFields) => void;
}

const BRAND_WORDMARK_SEPARATOR = ".";
const BRAND_NAME_SLOT = /\{name\}/g;
const BRAND_NO_VALUE = "";
const BRAND_MANIFEST_LINK = "link[rel=\"manifest\"]";
const BRAND_MANIFEST_PREFIX = "/manifests/";
const BRAND_MANIFEST_SUFFIX = ".json";
const BRAND_HREF = "href";
const BRAND_CONTENT = "content";
const BRAND_LABEL = "aria-label";
const BRAND_WWW = /^www\./;
const BRAND_DISPLAY = "display";
const BRAND_SHOWN = "inline";
const BRAND_NOT_SHOWN = "none";

const brandFieldOf = (fields: BrandFields, value: string): string =>
  Object.hasOwn(fields, value) ? fields[value as BrandField] : BRAND_NO_VALUE;

// data-brand="name|head|tail": the text is that field.
// data-brand-template="Connect an app — {name}": the text is the template filled.
// data-brand-content / data-brand-label="name": that attribute is the field.
// data-brand-shown="tail": shown only when that field isn't empty (the
// wordmark's dot, for a name with nothing after it).
const BRAND_BINDINGS: readonly BrandBinding[] = [
  { selector: "[data-brand]", attribute: "data-brand",
    fill: (element, value, fields) => { element.textContent = brandFieldOf(fields, value); } },
  { selector: "[data-brand-template]", attribute: "data-brand-template",
    fill: (element, value, fields) => { element.textContent = value.replace(BRAND_NAME_SLOT, () => fields.name); } },
  { selector: "[data-brand-content]", attribute: "data-brand-content",
    fill: (element, value, fields) => { element.setAttribute(BRAND_CONTENT, brandFieldOf(fields, value)); } },
  { selector: "[data-brand-label]", attribute: "data-brand-label",
    fill: (element, value, fields) => { element.setAttribute(BRAND_LABEL, brandFieldOf(fields, value)); } },
  { selector: "[data-brand-shown]", attribute: "data-brand-shown",
    fill: (element, value, fields) => {
      element.setAttribute(BRAND_DISPLAY, brandFieldOf(fields, value) ? BRAND_SHOWN : BRAND_NOT_SHOWN);
    } },
];

// The site serving `hostname` (a www. host is its bare host's), else the default.
function brandOf(brands: Brands, hostname: string): Brand {
  const host = hostname.replace(BRAND_WWW, BRAND_NO_VALUE);
  return brands.sites.find((brand) => brand.hosts.includes(hostname) || brand.hosts.includes(host)) ?? brands.fallback;
}

// The wordmark's parts: the name split at its last dot ("openfeed", "dev"),
// the whole name bold when it has none.
function brandFields(brand: Brand): BrandFields {
  const dot = brand.name.lastIndexOf(BRAND_WORDMARK_SEPARATOR);
  const split = dot > 0;
  return {
    name: brand.name,
    head: split ? brand.name.slice(0, dot) : brand.name,
    tail: split ? brand.name.slice(dot + 1) : BRAND_NO_VALUE,
  };
}

// Fill every slot under `root` with `brand`, and point the manifest at the
// site's own (an unnamed site has none, so the default's stays).
function applyBrand(brand: Brand, root: ParentNode = document): void {
  const fields = brandFields(brand);
  for (const { selector, attribute, fill } of BRAND_BINDINGS) {
    root.querySelectorAll(selector).forEach((element) => { fill(element, element.getAttribute(attribute) ?? BRAND_NO_VALUE, fields); });
  }
  if (brand.site_id) {
    root.querySelector(BRAND_MANIFEST_LINK)?.setAttribute(BRAND_HREF, BRAND_MANIFEST_PREFIX + brand.site_id + BRAND_MANIFEST_SUFFIX);
  }
}
