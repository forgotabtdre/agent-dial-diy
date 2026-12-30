# Stand

A 45 degree desk stand for the CrowPanel 1.46". Sizes in mm; made for PETG.

| File | Part | Filament |
| --- | --- | --- |
| `1-shell.stl` | Curved outer shell | Base color |
| `2-seat-disc.stl` | Disc the display and ring screw to; drops into the shell from the front | Base color |
| `3-bottom-plate.stl` | Closes the shell and holds the USB cable with a zip tie | Base color |
| `4-sleeve.stl` | Diffuser ring around the display | Translucent |

## Printing

The original uses Bambu Lab PETG Basic in black for the base parts and Bambu Lab PETG Translucent for the ring, on a
0.4 mm nozzle with 0.2 mm layers and no supports. The shell has 3 walls and 15% infill, the disc and bottom plate 3 walls
and 100% infill, and the ring 2 walls and 10% infill.

Other brands may fit or diffuse the light differently. Print the ring first and check that it fits the display and that
the dial turns and presses freely.

## Screws

- Three M2x8: display and ring to the seat disc.
- Three M3x8: seat disc to the shell, from inside.
- Four M3x8: bottom plate to the shell, from below.

Use pan or button heads for the M3 screws, up to 6.6 mm wide and without attached washers, so they fit the pockets. They
cut their own thread in the plastic, so don't overtighten them.

`stand3.py` generates the first three (needs `manifold3d`, `trimesh`, `numpy`).
