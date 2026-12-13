# lectern. brand

Part of the jgkd.dev family: dark background, light grey text, Rethink Sans in heavy weights, green trailing full stop.

The mark is a soundwave that ends in the full stop: the app hears the lecture and turns it into a finished sentence.

| File | Use |
|---|---|
| `mark-dark` / `mark-light` | Logo on dark / light backgrounds |
| `icon.svg`, `icon-512.png` | App and PWA icon |
| `favicon.svg`, `favicon.ico`, `apple-touch-icon.png` | Browser tab, home screen |
| `wordmark-dark` / `wordmark-light` | Mark + "lectern." lockup |
| `og-image` | 1200×630 link preview and README banner |

Text is outlined, so no font install is needed.

```css
:root {
  --bg: #0d1117;  --surface: #161b22;  --border: #30363d;
  --fg: #c9d1d9;  --fg-muted: #8b949e;
  --accent: #34d399;        /* primary actions, focus, links */
  --accent-strong: #059669; /* green on light backgrounds */
  --rec: #f87171;           /* only while capturing audio */
  --glow-green: rgba(52,211,153,.22);  --glow-blue: rgba(59,130,246,.12);
  --radius: 12px;
  --font: "Rethink Sans", system-ui, sans-serif;
}
```

Background: `--bg`, dot grid (1.5px dots, 32px spacing, `--fg` at 9%), green glow bottom-left, blue glow top-right.

Voice: short lowercase headings with a green full stop ("lectures.", "transcript.", "notes.").
