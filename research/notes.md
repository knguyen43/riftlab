# Riftbound data provenance

- Retrieved 2026-11-29 from Riot Games official live gallery: https://playriftbound.com/en-us/card-gallery/
- The gallery embeds all records under `__NEXT_DATA__.props.pageProps.page.blades[2].cards.items`; this snapshot had 1,408 printings. All 30 distinct cards in the supplied list were found.
- `cards.json` contains only the chosen base printings and the exact supplied deck sections. `image` URLs point directly to Riot's public CDN. Artwork and text belong to Riot Games.
- Legend is labeled “Blade Dancer” in the gallery with tag “Irelia”; normalized display name is “Irelia, Blade Dancer” to match the supplied list.
- Printed card text is represented in `rules`; numeric power in `power`, domains in `domain` and `domains`. `null` power means no printed power cost. Might on equipment is its granted Might.
- Symbols use `{energy:N}`, `{power:calm}`, `{power:chaos}`, `{power:rainbow}`, `{might}`, `{exhaust}`. `[>]` is the separator printed for triggered/activated abilities.

## Authoritative setup rules

Rules Hub: https://playriftbound.com/en-us/rules-hub/
Core Rules (last updated 2026-10-09): https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf

- 103.3: at least40 Main Deck cards including chosen champion. Supplied list is39 shuffled cards +1 chosen champion =40.
- 112: chosen champion starts in Champion Zone; do not include it in opening draw pool.
- 116: draw4.
- 117: choose up to2 cards to set aside; draw same number; recycle set-aside cards after replacement draws.
- 417.1: recycle puts cards on bottom of corresponding deck. They are not shuffled back.
- 488.4–5: 1v1 match has2 active battlefields,1 selected by each player from their own3. Used battlefields are removed for later games in match.
- 488.7: player going second channels1 extra rune during first Channel Phase. 1v1 does not skip first player's first draw.

## Caveat

The gallery publishes printed text; current rules and errata can override wording. The official Origins, Spiritforged, and Unleashed errata pages were checked for the selected card names; no direct matches found in the browser extracts. Future training/rules implementation should pin and review official errata and FAQ text, rather than treat this card JSON alone as a rules engine.

Official deckbuilding primer confirms champion counting: https://playriftbound.com/en-us/news/rules-and-releases/deckbuilding-primer/
