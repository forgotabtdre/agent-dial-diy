# LovyanGFX changes for this display

Two files from LovyanGFX 1.2.7 with Elecrow's changes, copied from their
[CrowPanel 1.46" repository](https://github.com/Elecrow-RD/CrowPanel-1.46inch-HMI-ESP32-Rotary-Display). `setup.ps1` copies them
over the published library.

- `Panel_ST77961.hpp` has the startup sequence for this screen.
- `Bus_RGB.cpp` has the changes it needs to compile with ESP32 core 3.3.8.
