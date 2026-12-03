"""Named metaparameters and model identifiers, so call sites never hardcode them.

Referenced by src/seb_now/*.py. Grouped
by which file each constant belongs to; a string identifier that names an
external model gets a StrEnum member instead of a bare literal.
tests/test_constants_convention.py enforces the "no literal in a class
instantiation" half of this in CI.
"""

from __future__ import annotations

from enum import StrEnum


class SourceType(StrEnum):
    MAINSTREAM_MEDIA = "mainstream_media"
    YOUTUBE_LONGFORM = "youtube_longform"
    DIRECT_LINK = "direct_link"


# styles.py — the JSON Schema keywords and types a style type's stored schema
# may use (20261020120000_style_types.sql); anything else is refused.
class SchemaKeyword(StrEnum):
    TYPE = "type"
    PROPERTIES = "properties"
    REQUIRED = "required"
    ADDITIONAL_PROPERTIES = "additionalProperties"
    DEFS = "$defs"
    REF = "$ref"
    ENUM = "enum"
    DESCRIPTION = "description"
    PATTERN = "pattern"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"


class JsonType(StrEnum):
    OBJECT = "object"
    STRING = "string"
    NUMBER = "number"


# styles.py — where a token's $ref points: one of the schema's own $defs
DEFS_PREFIX = "#/$defs/"
# styles.py — an enum token's field is lax inside the strict model, so a
# keyword's plain string reads as its StrEnum member (strict wants a member)
ENUM_TOKEN_STRICT = False
# styles.py — a token `column_width` is the CSS custom property `--column-width`
CSS_TOKEN_PREFIX = "--"
# styles.py — a token name the CSS may carry: the same rule as the meta-schema's
# propertyNames, checked again before a name is written into the page's <style>
STYLE_TOKEN_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"
# site.py — the legacy entities.kind every style has
STYLE_ENTITY_KIND = "style"

# site.py — topic chips shown per article, highest-p first
ARTICLE_TOPIC_CHIPS = 2
# site.py — entity chips shown per article (bottom left, beside its votes),
# highest-p first
ARTICLE_ENTITY_CHIPS = 3
# site.py — link_entities.found_in of a link's source tag (the channel, account
# or feed it came from, 20261017140000_source_entities.sql): linked from the
# domain line, never one of the entity chips. The page script has the same value.
SOURCE_FOUND_IN = "source"
# site.py — placeholder rows shown where a page of links is loading
FEED_SKELETON_ROWS = 3
# site.py — per-source favicon in each article's left column; {host} is the
# link's host without "www.". DuckDuckGo's service, not Google's, so a
# visitor's browser doesn't report every source it renders to Google.
FAVICON_URL_TEMPLATE = "https://icons.duckduckgo.com/ip3/{host}.ico"
# site.py — articles pre-rendered into index.html; the page loads the rest
# (and search results) from Supabase in pages of the same size as you scroll.
FEED_PAGE_SIZE = 30
# site.py — the "Find sources" button on a topic's or an entity's page opens
# Claude with a prompt prefilled; {prompt} is the URL-encoded text of
# FIND_SOURCES_PROMPT (a topic's {name}, {path} and {description}) or
# FIND_ENTITY_SOURCES_PROMPT (an entity's {name} and {kind}), filled by the
# page script, which also supplies the site's {host} and its MCP server's
# {mcp_url}.
FIND_SOURCES_URL_TEMPLATE = "https://claude.ai/new?q={prompt}"
FIND_SOURCES_PROMPT = (
    "Find sources that regularly cover {name} (the topic `{path}` on {host}: {description}). "
    "Look for YouTube channels, Mastodon accounts and RSS or web feeds. "
    "If you have the {host} connector ({mcp_url}), first call get_links_by_topic with "
    '"{path}" to see what the feed already carries, and don\'t suggest those sources. '
    "For each source give its YouTube channel id (UC…), its Mastodon handle as "
    "handle@instance, or its feed URL, plus one line on why it fits."
)
FIND_ENTITY_SOURCES_PROMPT = (
    "Find sources that regularly cover {name} (an entity on {host}, kind: {kind}). "
    "Look for YouTube channels, Mastodon accounts and RSS or web feeds that report on it, "
    "including its own official ones. "
    "If you have the {host} connector ({mcp_url}), first call search_links with "
    '"{name}" to see what the feed already carries, and don\'t suggest those sources. '
    "For each source give its YouTube channel id (UC…), its Mastodon handle as "
    "handle@instance, or its feed URL, plus one line on why it fits."
)
# llms.py — written under dist/ so it is served at seb.now/llms.txt (the
# llmstxt.org convention): templates/llms.txt, then the pre-rendered links
# under this heading.
LLMS_TXT_PATH = "llms.txt"
LLMS_TXT_LINKS_HEADING = "Latest links"
# Separates a link's domain from its topics in its line.
LLMS_TXT_NOTE_SEPARATOR = " · "

# site.py — value of every field in the #article-template markup, which the
# page script overwrites per link
TEMPLATE_ARTICLE_BLANK = ""

# sanitize.py — safe_http_url
# Schemes a feed/post URL may use when rendered into an href or src.
SAFE_URL_SCHEMES: frozenset[str] = frozenset({"http", "https"})
# sanitize.py — is_safe_slug: a post slug becomes a filesystem path and a URL
# segment, so it's limited to lowercase letters, digits and inner hyphens.
POST_SLUG_PATTERN = r"[a-z0-9]+(?:-[a-z0-9]+)*"

# consent.py — where the OAuth consent page is written under dist/; must match
# the Authorization Path set in Supabase (Authentication → OAuth Server).
OAUTH_CONSENT_PATH = "oauth/consent"
# connect.py — where the follow extension's Connect opens: seb.now/connect.
CONNECT_PATH = "connect"

# site.py / consent.py — supabase-js's self-contained UMD build (no imports of
# its own), so the CSP can allow this one URL rather than a whole CDN origin.
# The integrity is the file's SHA-384 (it comes verbatim from the npm package):
# change both together.
SUPABASE_JS_URL = "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.117.2/dist/umd/supabase.js"
SUPABASE_JS_INTEGRITY = "sha384-Rj26LVGvoeRVR6+mwQmFfcR3QOBEwT+ZmuCWpuiqeTzJpCs0ER4ITAWGb4Hiy3Ok"
# site.py / posts.py — Content-Security-Policy origins for the Google Fonts
# stylesheet and the font files it references.
GOOGLE_FONTS_STYLESHEET_ORIGIN = "https://fonts.googleapis.com"
GOOGLE_FONTS_FILE_ORIGIN = "https://fonts.gstatic.com"
# sanitize.py — the CSP source for the page's own origin
SELF_SOURCE = "'self'"

# Pixel sizes of the feed rows' Lucide icons: the swipe tints, the score and the reply button.
SWIPE_ICON_SIZE = 18
SCORE_ICON_SIZE = 13
REPLY_ICON_SIZE = 16
# The feed's first covers are its likely Largest Contentful Paint, so the build
# loads this many eagerly (the first with fetchpriority="high") and the rest lazily.
EAGER_COVERS = 2

# pwa.py — the installable app: dist/manifest.json, the icons and dist/sw.js.
APP_DESCRIPTION = "Links worth reading, ranked by your own taste."
APP_START_URL = "/"
APP_DISPLAY = "standalone"
APP_CATEGORY = "news"
MANIFEST_PATH = "manifest.json"
# brand.py — one manifest per site under this folder (named by site id), which
# the page script links to on that site's hosts; manifest.json is the default's.
MANIFESTS_DIR = "manifests"

# brand.py — which site the pages are built for and what names it on them.
# The default site is the one serving SITE_HOST (the build's environment),
# else the one serving fediverse_host(). Placeholders sit outside scripts; the
# wordmark is the name split at its last dot ("openfeed" accent-dot "dev").
SITE_HOST_ENV = "SITE_HOST"
FEDIVERSE_HOST_FUNCTION = "fediverse_host"
SITE_ORIGIN_SCHEME = "https://"
BRAND_WORDMARK_SEPARATOR = "."
BRAND_NAME_PLACEHOLDER = "__BRAND_NAME__"
BRAND_HEAD_PLACEHOLDER = "__BRAND_HEAD__"
BRAND_TAIL_PLACEHOLDER = "__BRAND_TAIL__"
BRAND_ORIGIN_PLACEHOLDER = "__BRAND_ORIGIN__"
# The wordmark dot's SVG display: shown only when the name has a part after it.
BRAND_DOT_DISPLAY_PLACEHOLDER = "__BRAND_DOT_DISPLAY__"
BRAND_DOT_SHOWN = "inline"
BRAND_DOT_HIDDEN = "none"
# Pages fill brand placeholders only in markup, never inside a script
# (whose hash the CSP already holds).
SCRIPT_ELEMENT_PATTERN = r"(<script\b[^>]*>.*?</script>)"
BRAND_JS_PLACEHOLDER = "__BRAND_JS__"
SITE_BRANDS_PLACEHOLDER = "__SITE_BRANDS__"
SERVICE_WORKER_PATH = "sw.js"
FAVICON_SVG_PATH = "favicon.svg"
# PNG icons, by edge in pixels: the two sizes Android needs to install, and
# Apple's home-screen icon (opaque, it draws its own corners).
ICON_PATH_TEMPLATE = "icon-{size}.png"
MASKABLE_ICON_PATH_TEMPLATE = "icon-maskable-{size}.png"
APPLE_TOUCH_ICON_PATH = "apple-touch-icon.png"
ICON_SIZE_SMALL = 192
ICON_SIZE_LARGE = 512
APPLE_TOUCH_ICON_SIZE = 180
# Drawn this many times larger, then downscaled, for anti-aliased edges.
ICON_SUPERSAMPLE = 4
# The icon's geometry, as fractions of its edge: the block's face, how far its
# slab extrudes down-right, its outline, and the "." from the wordmark.
ICON_FACE_START = 0.12
ICON_FACE_END = 0.76
ICON_DEPTH = 0.12
ICON_LINE = 0.045
ICON_DOT_RADIUS = 0.11
# A maskable icon is cropped to as little as the circle of 40% radius around
# its centre (the safe zone), so its block is drawn this much smaller, centred.
MASKABLE_SCALE = 0.66
# Apple only rounds the corners, so its icon's block can fill more of it.
APPLE_ICON_SCALE = 0.84
# Manifest shortcuts: a long-press on the icon opens a sort order's page.
SHORTCUT_LATEST_NAME = "Latest"
SHORTCUT_LATEST_URL = "/o/latest"
SHORTCUT_TOP_NAME = "Top"
SHORTCUT_TOP_URL = "/o/top"
# The service worker's cache is named after this many hex digits of the
# built index page's SHA-256, so every deploy gets a fresh cache.
SERVICE_WORKER_VERSION_LENGTH = 16
