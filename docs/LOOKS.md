# TFS whole-video looks (look cards)

The owner, 2026-11-30: "Also for the creativity/style/design, you need to use different styles as well and not just a
templated one that we have. Also use full vertical/full screen b-rolls as well often too. We need to have different
styles/designs of the video as whole for TFS."

Every Atlas piece now gets one whole-video look. The planner, the shot kinds, the captions, the watermark, the sound
and every gate are the same in all looks; what changes is the palette, the type, the backdrop, how cards and photos
are treated and how shots enter. The pick (`src/tfs/media/looks.py`) takes the look that best fits the topic, never
the look of the piece just before it, and keeps it through every fix round. `config/channel.yaml` `video.looks`
lists which looks may be used for Shorts and for long-forms.

Shared by every look: the TFS handle top-left on verticals, karaoke captions at 72%, the vertical safe area (6% to
86% of the width), key-word boxes (red, gold for numbers), the persistent map, honest source badges, licensed photos
only, and no em or en dashes on screen.

| Look | Built from (style atlas) | Palette | Type | Backdrop and cards | Photos | Entrance | Fits |
|---|---|---|---|---|---|---|---|
| `paper` Atlas Paper | TFS style v2, approved 2026-11-24 | cream paper, ink navy, TFS red, teal, flag gold | Anton, Montserrat, Georgia | paper texture with creases; ink-outlined cards with a hard shadow | paper grade | rise and fade | civics, the Constitution, elections, Congress |
| `case` Case File | 21 Pin Wall | cork brown, index-card cream, deep red, highlighter gold | Anton headlines, Courier Prime typewriter body, Mansalva marker notes | seeded cork texture; cards pinned with a red pushpin, ruled lines, a slight tilt; photos as pinned prints; sticky-note labels | warm sepia, vignette, grain | drop and settle | audits, COA, ghost projects, cases, impeachment, accountability |
| `blueprint` Blueprint | 05 Blueprint Build | drafting blue, white line, coral, amber, cyan | Oswald headlines, Inter body, Courier Prime labels | blue grid paper; outline cards with a dashed dimension frame, square corners | blue duotone with the grid over it | left-to-right wipe | budgets, roads, rail, infrastructure, how a process works |
| `night` Night Desk | 07 Neon Sign, 11 LED Wall | near-black navy, signal red, mint, warm yellow | Bebas Neue headlines, Inter body | LED dot grid with a red glow at the top; dark glass panels with a glowing red top edge; numbers glow | darkened, cooler | fast scale-in | prices, scams, security, the sea, breaking stories |
| `film` Documentary | 24 Museum Gallery, editorial photo-led | warm black, bone white, rust, sand | Playfair Display headlines, Inter body | dark vignette; no boxes, a rust rule on top; photo at least every 7 s on Shorts | warm cinematic grade, grain | slow dissolve | OFWs, history, places, disasters, everyday lives |

Full-screen photos: on a Short every b-roll shot and every media card that finds a photo fills the screen
(`SPEC.fullMedia`), with the lower third and side rows over a dark fade. The planner asks for one at least every
10 s (7 s in the Documentary look), re-plans scenes that leave a longer gap, and fills gaps a search could not with
the reviewed b-roll library (`config/broll_library.yaml`, `src/tfs/media/broll_library.py`), each photo always shown
with its own honest label.

Fonts are OFL (licences beside them in `assets/fonts/`). Fonts without the peso sign take it from Anton or Inter.
