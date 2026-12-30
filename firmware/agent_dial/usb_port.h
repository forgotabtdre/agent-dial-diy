// USB serial through Espressif's own driver. Arduino's HWCDC (core 3.3.8) can
// leave a message waiting until the next one is sent: 17% of single messages
// were still missing after 3 s, which felt like the dial freezing.
#pragma once
#include <Arduino.h>
#include <driver/usb_serial_jtag.h>

class UsbPort : public Print {
  uint8_t in[256];
  int have = 0, next = 0;

public:
  uint32_t waitMs = 0;  // 0: never stall when no PC is listening

  void begin() {
    usb_serial_jtag_driver_config_t c = {};
    c.tx_buffer_size = 4096;
    c.rx_buffer_size = 8192;
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&c));
  }
  int read() {
    if (next == have) {
      next = 0;
      have = max(0, usb_serial_jtag_read_bytes(in, sizeof(in), 0));
      if (!have) return -1;
    }
    return in[next++];
  }
  size_t write(uint8_t c) override { return write(&c, 1); }
  size_t write(const uint8_t *data, size_t n) override {
    size_t sent = 0;
    while (sent < n) {  // the driver takes a piece whole or not at all
      size_t piece = min(n - sent, (size_t)1024);
      int r = usb_serial_jtag_write_bytes(data + sent, piece, pdMS_TO_TICKS(waitMs));
      if (r <= 0) break;
      sent += r;
    }
    return sent;
  }
  using Print::write;
};
