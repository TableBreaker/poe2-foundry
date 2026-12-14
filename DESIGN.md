# Design System: PoE2 Foundry Workbench (暗黑铸铁工作台)

## 1. Visual Theme & Atmosphere
An atmospheric, precision-engineered dark workbench inspired by a quiet forge and an architectural drafting table. Built for long theorycrafting sessions in Path of Exile 2, the interface balances rich tabular/encyclopedia data with calm visual breathing room.

- **Density:** Daily App Balanced (`6 / 10`) — generous internal padding inside primary workspaces paired with crisp `1px` structural hairlines to separate dense game data without visual clutter.
- **Motion:** Fluid CSS Spring (`6 / 10`) — weighty, tactile transitions using `cubic-bezier(0.22, 1, 0.36, 1)`, hardware-accelerated `transform` and `opacity` only, skeletal shimmer loaders, and subtle staggered reveals.

## 2. Color Palette & Roles
All neutral surfaces stay strictly within a single cool-charcoal Zinc scale — never pure black (`#000000`), never fluctuating between warm and cool grays, and strictly free of purple/blue neon gradients.

- **Obsidian Forge** (`#111214`) — Primary canvas background, deep Zinc-950 base
- **Cast Iron Surface** (`#16181C`) — Elevated panels, top bars, assistant message containers, modal body
- **Smoked Steel** (`#1D2026`) — Secondary interactive surfaces, active tabs, hover states, table headers
- **Slate Hairline** (`#272B33`) — 1px structural borders, dividers, input outlines
- **Soft Hairline** (`rgba(255, 255, 255, 0.06)`) — Subtle inner separators and table row borders
- **Alabaster Ink** (`#ECEEF2`) — Primary text, high contrast without harsh pure-white glare
- **Muted Pewter** (`#8B92A0`) — Secondary text, labels, metadata, inactive navigation
- **Dim Graphite** (`#5C6370`) — Placeholders, disabled labels, tertiary annotations
- **Forge Bronze** (`#C29B61`) — **Singular Primary Accent** (saturation ~44%, well below 80% cap). Used exclusively for primary CTAs, active tabs, focus rings, and key highlights
- **Forge Bronze Tint** (`rgba(194, 155, 97, 0.12)`) — Active sidebar selection fill, subtle highlight badges
- **Crimson Rust** (`#C95D63`) — Destructive actions (Stop / Delete) and inline error states

### Subordinate PoE2 Domain Semantic Tints (Game Data Cards Only)
Reserved strictly for authentic in-game item/gem recognition inside encyclopedia cards and inline references:
- **Unique Burnished Copper** (`#C97E46`) — Unique item titles and linked unique chips
- **Affix Slate Blue** (`#8EA2D8`) — Desaturated item modifier text on dark cards
- **Gem Verdigris** (`#5AB3AC`) — Desaturated skill/support gem references and timers

## 3. Typography Rules
Dashboard-exclusive sans-serif + monospace pairing. Zero generic serifs; `Inter` is strictly banned.

- **Display / UI Sans:** `"Outfit"`, `"Geist"`, `"PingFang SC"`, `"Noto Sans SC"`, sans-serif — Track-tight headings (`-0.02em`), hierarchy driven by weight (`500`–`600`) and luminance contrast rather than oversized text.
- **Body Copy:** Relaxed line-height (`1.62`), comfortable reading measure (`65ch` max-width on prose paragraphs in detail panels), `14px` base size.
- **Monospace (High-Density Numbers & Metadata):** `"JetBrains Mono"`, `"Geist Mono"`, `ui-monospace`, `SFMono-Regular`, monospace with `font-variant-numeric: tabular-nums` — enforced on all item levels, mod weights, and skill level tables.
- **Banned:** `Inter`, `Times New Roman`, `Georgia`, `Garamond`, `Palatino`, decorative serif headings.

## 4. Component Stylings
- **Buttons:** Flat tactile surfaces with subtle `1px` borders, `8px` radius, zero neon outer glow. Active press gives crisp `transform: translateY(1px) scale(0.985)` feedback. Primary CTAs use solid Forge Bronze (`#C29B61`) with Obsidian Forge (`#111214`) ink; secondary actions use ghost/outline Smoked Steel surfaces. Minimum interactive height `32px` (desktop compact toolbar) / `44px` on mobile touch viewports.
- **Cards & Containers:** Used only where elevation communicates hierarchy (e.g., PoE2 in-game item cards). Tinted deep shadows (`rgba(7, 8, 10, 0.55)`), `10px`–`12px` corners. High-density data lists (mods, anoints) rely on `1px` hairline dividers and negative space instead of heavy nested boxes.
- **Inputs & Forms:** Labels positioned cleanly above inputs, `1px` Slate Hairline stroke on Obsidian Forge fill, subtle Forge Bronze border + `2px` soft ring (`rgba(194, 155, 97, 0.22)`) on focus. No floating labels.
- **Icons:** Crisp `1.5px`-stroke minimal inline SVGs (`14px`–`16px`) inheriting `currentColor`. Zero emojis anywhere in UI chrome or status messages.
- **Loaders:** Skeletal shimmer bars matching card/row geometry during data fetches. Zero generic circular spinners.

## 5. Layout Principles
- Use the full window for one atlas view at a time. Keep the tab bar horizontally scrollable on small screens.
- **Viewport Containment:** Root shell locked to `height: 100dvh; width: 100vw` (`min-height: 100dvh`) — never `100vh` alone to avoid mobile viewport jumps.
- **Spatial Separation:** Zero overlapping elements; sticky table headers and floating tooltips occupy dedicated layers without occluding adjacent controls.

## 6. Motion & Interaction
- **Easing Curve:** `--ease-spring: cubic-bezier(0.22, 1, 0.36, 1)` for drawers, modals, hover lifts, and tab switches; `--ease-snap: cubic-bezier(0.2, 0.8, 0.2, 1)` for tactile button presses.
- **Hardware Acceleration:** Animate exclusively via `transform` and `opacity` (plus color/border transitions). Never animate `top`, `left`, `width`, or `height` in keyframes.

## 7. Anti-Patterns (Strictly Banned)
- No emojis anywhere in UI buttons, headers, badges, or status strings
- No `Inter` font and no generic serif fonts
- No pure black (`#000000`) backgrounds
- No purple/blue neon gradients or glowing outer button shadows
- No oversaturated accents (> 80% saturation)
- No 3-column equal-width generic feature card grids
- No fabricated metrics or fake uptime/SLA statistics
- No circular loading spinners where skeletal shimmer or progress bars belong
