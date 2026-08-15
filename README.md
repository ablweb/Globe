# globe

A small, self-contained template for embedding an interactive 3D world map in a web page.

Built with [Three.js](https://threejs.org/) for the globe, [earcut](https://github.com/mapbox/earcut)
for polygon triangulation, and [Leaflet](https://leafletjs.com/) for the
satellite imagery inset. Country geometry comes from
[Natural Earth](https://www.naturalearthdata.com/) 1:50m data.

## Quick start

```bash
cd src
python3 build.py
```

## Params

| command | output | level |
|---|---|---|
| `python3 build.py` | `globe.html` | default. Sovereign UN-member countries, plus a hand-picked set of notable microstates. |
| `python3 build.py --all` | `globe_all.html` | everything. Every dependency, disputed territory, microstate, and tiny island. |
| `python3 build.py --minimal` | `globe_minimal.html` | same as default, minus the hand-picked microstates too. |

Other build flags:

```
--min-area FLOAT           drop entities/pieces smaller than this, in square degrees
--simplify-tolerance FLOAT douglas-peucker simplification tolerance in degrees
--data PATH                use an existing entities json instead of regenerating it
--out PATH                 output html path
```

## Runtime config and theme

Everything the app renders reads from a single `CONFIG`/`THEME` object built

```html
<script>
  window.GLOBE_CONFIG = {
    theme: "light",       // "dark" (default), "light", or a full custom palette object
    zoomSpeed: 0.8,
    autoRotate: false,
    autoRotateSpeed: 0.5,
    rotateSpeedRange: [0.2, 0.6],
    minDistanceFactor: 1.22,
    maxDistanceFactor: 4.2,
  };
</script>
<script type="module">/* the built globe.html's own script goes here */</script>
```

A custom theme needs these keys:

```
bg, ocean, land, borderLine, accent, accentLight, graticule, atmosphere   (hex numbers)
text, textDim, textFaint, panelBg, panelBorder                           (CSS color strings)
```

## API

UI panels

`createPanel`:

```js
const myPanel = createPanel({
  dock,       // optional: "dockLeft" or "dockRight", makes it a pinned panel
              // omit it for a dynamic panel that hugs the globe curve, the default
  id,         // element id
  label,      // small header text
  wide,       // use the wider size variant
  hidden,     // start hidden, use showPanel to reveal it later
  resizable,  // let the user resize it, off by default
});

showPanel(myPanel);
hidePanel(myPanel);
```

Objects marker

```js
// position any THREE.Object3D at a lon/lat on the globe
placeOnGlobe(myMesh, lon, lat, {
  radius,  // distance from the globe center, defaults to just above the surface
  orient,  // align local up to the surface normal, default true, no effect on a Sprite
});

// register a per-frame update, for anything that moves or animates on its own
const unregister = addDynamicObject((now) => {
  myMesh.rotation.y = now / 1000;
});
// call unregister() to stop the callback
```
