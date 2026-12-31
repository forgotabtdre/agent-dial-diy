# Printed stand

A desk stand that holds the CrowPanel 1.46" at 45°. It's designed for PETG.

| File | Part | Filament |
| --- | --- | --- |
| `1-shell.stl` | Curved outer shell | Solid color |
| `2-seat-disc.stl` | Mounting disc that holds the display and ring | Solid color |
| `3-bottom-plate.stl` | Bottom plate, with a zip tie point for the USB cable | Solid color |
| `4-sleeve.stl` | Diffuser ring around the display | Translucent |

## Print settings

Use a 0.4 mm nozzle and 0.2 mm layers, without supports.

| Part | Walls | Infill |
| --- | --- | --- |
| Shell | 3 | 15% |
| Mounting disc and bottom plate | 3 | 100% |
| Diffuser ring | 2 | 10% |

I used Bambu Lab PETG Basic in black and Bambu Lab PETG Translucent. Other brands may fit or diffuse the light a little
differently, so print the ring first. Check that it fits the display and that the dial turns and presses freely.

## Assembly

| Step | Screws |
| --- | --- |
| 1. Screw the display and ring to the mounting disc | Three M2×8 |
| 2. Drop the disc into the shell from the front and screw it in from inside | Three M3×8 |
| 3. Hold the USB cable to the bottom plate with a zip tie | None |
| 4. Screw the bottom plate to the shell from below | Four M3×8 |

To make the stand heavier, add 1/4 oz stick-on wheel weights to the pockets in the bottom plate before you close it.

Use pan or button heads for the M3 screws, no wider than 6.6 mm and without attached washers, so they fit the pockets. The
screws cut their own thread in the plastic, so don't overtighten them.

## Change the design

`stand3.py` generates the shell, mounting disc and bottom plate. It needs `manifold3d`, `trimesh` and `numpy`.
