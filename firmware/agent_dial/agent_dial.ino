// Agent Dial: Elecrow CrowPanel 1.46" (ESP32-S3) as a status and voice remote.
// The dial is a thin client. The app on the computer owns all state and sends JSON lines
// over USB; the dial draws them and reports knob and touch input.
#include <Arduino.h>
#include <Wire.h>
#include <ArduinoJson.h>
#include <Adafruit_NeoPixel.h>
#include <LovyanGFX.h>
#include <cst816t.h>
#include "hud.h"
#include "secure_link.h"
#include "usb_port.h"

#define FW_VERSION "agent-dial 5.14"

// Pins from Elecrow's RotaryScreen_1_46 factory source.
static constexpr int PIN_LCD_PWR_A = 1, PIN_LCD_PWR_B = 2, PIN_LED_PWR = 17;
static constexpr int PIN_POWER_LIGHT = 40, PIN_BACKLIGHT = 46, PIN_LEDS = 48;
static constexpr int PIN_ENC_A = 45, PIN_ENC_B = 42, PIN_SWITCH = 41;
static constexpr int PIN_TOUCH_SDA = 6, PIN_TOUCH_SCL = 7;
static constexpr int PIN_TOUCH_RST = 13, PIN_TOUCH_IRQ = 5;
// From the schematic: half the battery voltage, the charger's active-low
// "charging" output, and the side I2C connector.
static constexpr int PIN_BAT_SENSE = 18, PIN_CHARGING = 15;
static constexpr int PIN_EXT_SDA = 38, PIN_EXT_SCL = 39;
// Optional: an LD2410C presence radar on the UART connector (its TX to our RX).
static constexpr int PIN_RADAR_RX = 44;
static constexpr int LED_COUNT = 8, W = 360, H = 360, CX = 180, CY = 180;
static constexpr uint32_t LINK_TIMEOUT_MS = 6000;

class LGFX : public lgfx::LGFX_Device {
  lgfx::Panel_ST77961 panel;
  lgfx::Bus_SPI bus;

public:
  LGFX() {
    auto b = bus.config();
    b.spi_host = SPI2_HOST;
    b.spi_mode = 0;
    b.freq_write = 80000000;
    b.freq_read = 20000000;
    b.spi_3wire = true;
    b.use_lock = true;
    b.dma_channel = SPI_DMA_CH_AUTO;
    b.pin_sclk = 10;
    b.pin_mosi = 11;
    b.pin_miso = -1;
    b.pin_dc = 3;
    bus.config(b);
    panel.setBus(&bus);
    auto p = panel.config();
    p.pin_cs = 9;
    p.pin_rst = 14;
    p.pin_busy = -1;
    p.memory_width = p.panel_width = W;
    p.memory_height = p.panel_height = H;
    p.readable = false;
    p.invert = false;
    p.rgb_order = true;
    p.dlen_16bit = false;
    p.bus_shared = false;
    panel.config(p);
    setPanel(&panel);
  }
};

LGFX gfx;
LGFX_Sprite canvas(&gfx);
// How the dial is mounted: quarters clockwise that the picture, touch and LEDs are turned.
int turned = 2, turnedSaved = 2;
uint32_t turnedAt = 0;
Adafruit_NeoPixel leds(LED_COUNT, PIN_LEDS, NEO_GRB + NEO_KHZ800);
cst816t touch(Wire, PIN_TOUCH_RST, PIN_TOUCH_IRQ);

struct Agent {
  String name, host;
  char status;  // w)orking b)locked d)one i)dle u)nknown p)c
  bool trusted;  // auto-approved
  String info;   // such as "12 min  ctx 32%"
};
static constexpr int MAX_AGENTS = 16;
Agent agents[MAX_AGENTS];
int agentCount = 0, selected = 0, level = 0;
String voice = "idle", text = "", replyPage = "";  // replyPage: "1 of 3"
int pet = 1;  // 0 off, else its style
UsbPort usb;
SecureLink wifi;
bool overWifi = false;  // which link the computer last used
enum Page { P_AGENTS, P_VOLUME, P_MIC, P_DIAL, P_LIGHTS, P_PRINT, P_SETTINGS, P_USAGE };  // ids shared with the app
struct {
  String name, value;
  int index, count, open;  // open: 1 choosing an option, 2 the one in use is showing
} setting;
struct {
  String label, reset, other, note;
  int percent;  // -1: not known
} usage;
uint32_t touchedAt = 0;  // when the screen last changed to something else
struct {
  bool ok, on;
  int percent;
  uint32_t color;
} light = {};
struct {
  String name, a, b, c;
  int percent = 0;
  char status = 'r';  // r)unning or preparing, p)aused, f)inished or failed, o)ffline
} job;
int dotCount = 4, dotIndex = 0;
int page = 0, volume = 0, brightness = 60, choice = 0, optionCount = 0;
bool speakerMuted = false, micMuted = false, lightsOff = false, dimmed = false, clipped = false, plain = false;  // plain: no reminders on a reply
String options[8];
uint32_t absentAfter = 60000, lastInput = 0, wakeUntil = 0;
uint32_t lastRx = 0, frames = 0;
volatile bool everLinked = false, dirty = true;
bool spriteOk = false;
SemaphoreHandle_t state;  // held while a message changes what draw() reads

enum Event : uint8_t { EV_CW, EV_CCW, EV_DOWN, EV_UP, EV_HOLD, EV_CLICK, EV_NEXT, EV_PREV };
QueueHandle_t events;

// Longest time spent in each part of the loop since the last "stat", in ms.
struct {
  uint32_t input, link, touch;        // linkTask
  uint32_t loop, draw, leds, show;    // drawing
  uint32_t badLines;
} worst = {};
struct Timed {
  uint32_t &slot, began = micros();
  explicit Timed(uint32_t &s) : slot(s) {}
  ~Timed() { slot = max(slot, (uint32_t)((micros() - began) / 1000)); }
};

static void emit(const String &line) {
  if (overWifi) wifi.send(line);
  else usb.print(line + "\n");
}

// ---- Presence radar (LD2410 report frames; it streams them unprompted)
struct Radar {
  HardwareSerial port{1};
  uint8_t f[64];
  size_t n = 0;
  uint32_t lastFrame = 0, lastSeen = 0;
  bool present = false;
  int cm = 0;

  void feed(uint8_t b) {
    static const uint8_t head[4] = {0xF4, 0xF3, 0xF2, 0xF1}, tail[4] = {0xF8, 0xF7, 0xF6, 0xF5};
    if (n < 4 && b != head[n]) {
      n = b == head[0] ? 1 : 0;
      if (n) f[0] = b;
      return;
    }
    f[n++] = b;
    if (n < 6) return;
    size_t len = f[4] | (f[5] << 8), total = len + 10;
    if (len < 13 || total > sizeof(f)) {
      n = 0;
      return;
    }
    if (n < total) return;
    n = 0;
    if (memcmp(f + total - 4, tail, 4) || f[7] != 0xAA) return;
    lastFrame = millis();
    present = f[8] != 0;  // 1 moving, 2 still, 3 both
    cm = f[15] | (f[16] << 8);
    if (present) lastSeen = lastFrame;
  }
  void poll() {
    while (port.available()) feed(port.read());
  }
  bool fitted() const { return lastFrame && millis() - lastFrame < 3000; }
} radar;

// Asleep only when a working radar says nobody is here.
static bool asleep() {
  uint32_t now = millis();
  return radar.fitted() && !radar.present && now - radar.lastSeen > absentAfter &&
         now - lastInput > absentAfter && (int32_t)(now - wakeUntil) > 0 && voice == "idle";
}

static uint32_t rgb(char s) {
  switch (s) {
    case 'w': return 0x2BB8FF;
    case 'b': return 0xFF8A00;
    case 'd': return 0x3DF08A;
    case 'i': return 0x6B8794;
    case 'p': return 0xB58CFF;
    default: return 0x444C56;
  }
}
static const char *label(char s) {
  switch (s) {
    case 'w': return "WORKING";
    case 'b': return "NEEDS YOU";
    case 'd': return "DONE";
    case 'i': return "IDLE";
    case 'p': return "KEYBOARD";
    default: return "UNKNOWN";
  }
}
using hud::scale;
static bool linked() { return everLinked && millis() - lastRx < LINK_TIMEOUT_MS; }

static void push(Event e) { xQueueSend(events, &e, 0); }

// The knob clicks twice per signal cycle: it rests with A and B both low, then both high.
// Count a step on reaching a rest, so contact bounce on the way cancels out.
static uint8_t knobPhase() {  // 0 to 3 clockwise; even is a rest
  bool a = digitalRead(PIN_ENC_A), b = digitalRead(PIN_ENC_B);
  return a ? (b ? 2 : 1) : (b ? 3 : 0);
}
static volatile uint32_t knobSteps = 0;
static uint8_t knobLast = 0;  // set before the interrupts start: from the wrong rest, the first click would be lost
void ARDUINO_ISR_ATTR knobMoved() {
  static int8_t moved = 0, way = 1;
  uint8_t now = knobPhase(), by = (now - knobLast) & 3;
  if (!by) return;
  knobLast = now;
  if (by != 2) way = by == 1 ? 1 : -1;
  moved += by == 2 ? 2 * way : way;  // 2: a phase was missed, so it went on the same way
  if (now & 1) return;
  if (abs(moved) >= 2) {
    Event e = moved > 0 ? EV_CW : EV_CCW;
    BaseType_t woke = pdFALSE;
    xQueueSendFromISR(events, &e, &woke);
    knobSteps = knobSteps + 1;
    if (woke) portYIELD_FROM_ISR();
  }
  moved = 0;
}

// Push switch, sampled every millisecond away from drawing.
void inputTask(void *) {
  bool stable = false, raw = false;
  uint32_t changed = 0;
  for (;;) {
    bool now = digitalRead(PIN_SWITCH) == LOW;
    if (now != raw) {
      raw = now;
      changed = millis();
    } else if (raw != stable && millis() - changed >= 20) {
      stable = raw;
      push(stable ? EV_DOWN : EV_UP);
    }
    vTaskDelay(1);
  }
}

// Touch: swipe changes page, tap the sides to step, tap the middle to press,
// rest a finger anywhere to talk. Settings ignore taps: only the knob changes them.
void pollTouch() {
  static bool down = false, holding = false, swiped = false;
  static int x0, y0, x, y;
  static uint32_t seen = 0, began = 0;
  uint32_t now = millis();
  if (touch.available() && touch.finger_num > 0) {
    int tx = constrain((int)touch.x, 0, W - 1), ty = constrain((int)touch.y, 0, H - 1), r = W - 1;
    x = turned == 0 ? tx : turned == 1 ? ty : turned == 2 ? r - tx : r - ty;
    y = turned == 0 ? ty : turned == 1 ? r - tx : turned == 2 ? r - ty : tx;
    seen = now;
    if (!down) {
      down = true;
      holding = swiped = false;
      x0 = x;
      y0 = y;
      began = now;
      touchedAt = now;  // brings the reminders back
    }
    int dx = x - x0, dy = y - y0;
    if (!holding && !swiped && abs(dx) > 50 && abs(dx) > abs(dy)) {
      swiped = true;
      push(dx < 0 ? EV_NEXT : EV_PREV);
    }
    if (!holding && !swiped && now - began > 350 && abs(dx) < 25 && abs(dy) < 25) {
      holding = true;
      push(EV_HOLD);
    }
  } else if (down && now - seen > 90) {
    down = false;
    if (holding) push(EV_UP);
    else if (!swiped && abs(x - x0) < 25 && abs(y - y0) < 25 && !(page == P_SETTINGS && voice == "idle"))
      push(x0 < 90 ? EV_CCW : (x0 >= 270 ? EV_CW : EV_CLICK));
  }
}

// Read-only hardware report.
void diag() {
  uint32_t mv = 0;
  for (int i = 0; i < 16; i++) mv += analogReadMilliVolts(PIN_BAT_SENSE);
  usb.waitMs = 200;
  usb.printf("{\"e\":\"diag\",\"bat_mv\":%lu,\"chg_pin\":%d,\"chip_c\":%.1f,\"enc\":[%d,%d,%d],\"steps\":%lu,",
                (unsigned long)(mv / 16 * 2), digitalRead(PIN_CHARGING), temperatureRead(),
                digitalRead(PIN_ENC_A), digitalRead(PIN_ENC_B), digitalRead(PIN_SWITCH), (unsigned long)knobSteps);
  // An address scan is no use here: empty writes report devices that do not
  // exist when sent from this core. Real reads are fine, so count those.
  int good = 0;
  for (int i = 0; i < 100; i++) {
    Wire.beginTransmission(0x15);
    Wire.write(0xA7);  // the touch chip's ID
    if (Wire.endTransmission(true) == 0 && Wire.requestFrom(0x15, 1) == 1) good += Wire.read() == touch.chip_id;
  }
  usb.printf("\"touch_reads_ok\":%d}\n", good);
  usb.waitMs = 0;
}

// Diagnostics and pairing: accepted from the USB cable only.
bool usbOnly(JsonDocument &doc) {
  if (doc["q"] == "stat") {
    usb.printf("{\"e\":\"stat\",\"fw\":\"%s\",\"turned\":%d,\"sprite\":%d,\"frames\":%lu,\"touch\":%d,"
                  "\"psram\":%lu,\"agents\":%d,\"sel\":%d,\"voice\":\"%s\",\"page\":%d,\"wifi\":%d,\"ip\":\"%s\","
                  "\"radar\":%d,\"present\":%d,\"cm\":%d,\"asleep\":%d,\"heap\":%lu,\"up_s\":%lu,"
                  "\"reset\":%d,\"max_ms\":[%lu,%lu,%lu,%lu,%lu,%lu,%lu],\"bad\":%lu}\n",
                  FW_VERSION, turned, spriteOk, (unsigned long)frames, touch.chip_id,
                  (unsigned long)ESP.getFreePsram(), agentCount, selected, voice.c_str(), page, wifi.up(),
                  wifi.ip().c_str(), radar.fitted(), radar.present, radar.cm, asleep(),
                  (unsigned long)ESP.getFreeHeap(),
                  (unsigned long)(millis() / 1000), (int)esp_reset_reason(), (unsigned long)worst.input,
                  (unsigned long)worst.link, (unsigned long)worst.touch, (unsigned long)worst.loop,
                  (unsigned long)worst.draw, (unsigned long)worst.leds, (unsigned long)worst.show,
                  (unsigned long)worst.badLines);
    worst = {0, 0, 0, 0, 0, 0, 0, worst.badLines};
    return true;
  }
  if (doc["q"] == "diag") {
    diag();
    return true;
  }
  if (doc["q"] == "shot") {  // one row of the frame as the panel gets it, for checking
    int y = constrain((int)(doc["y"] | 0), 0, H - 1);
    static uint8_t *held = nullptr;  // row 0 captures the frame, the other rows come from the same one
    if (!held) held = (uint8_t *)ps_malloc(W * H * 2);
    if (!held) return true;
    const uint8_t *px = held + y * W * 2;
    String hex;
    hex.reserve(W * 4 + 1);
    char h[3];
    if (!y) {
      xSemaphoreTake(state, portMAX_DELAY);  // not while it is being redrawn
      memcpy(held, canvas.getBuffer(), W * H * 2);
      xSemaphoreGive(state);
    }
    for (int i = 0; i < W * 2; i++) {
      snprintf(h, sizeof(h), "%02x", px[i]);
      hex += h;
    }
    usb.waitMs = 200;
    usb.printf("{\"e\":\"row\",\"y\":%d,\"d\":\"", y);
    usb.print(hex);
    usb.print("\"}\n");
    usb.waitMs = 0;
    return true;
  }
  if (doc["feed"].is<const char *>()) {  // test the radar parser without a radar
    String h = doc["feed"].as<String>();
    for (size_t i = 0; i + 1 < h.length(); i += 2) radar.feed(strtoul(h.substring(i, i + 2).c_str(), nullptr, 16));
    return true;
  }
  if (doc["wifi"].is<JsonObject>()) {
    JsonObject w = doc["wifi"];
    bool ok = wifi.provision(w["ssid"] | "", w["pass"] | "", w["key"] | "");
    usb.printf("{\"e\":\"wifi\",\"ok\":%d}\n", ok);
    return true;
  }
  return false;
}

void handleLine(const String &line, bool viaWifi) {
    JsonDocument doc;
    if (deserializeJson(doc, line)) {
      worst.badLines++;
      return;
    }
    if (!viaWifi && usbOnly(doc)) return;
    xSemaphoreTake(state, portMAX_DELAY);
    lastRx = millis();
    everLinked = true;
    overWifi = viaWifi;
    if (doc["a"].is<JsonArray>()) {
      agentCount = 0;
      for (JsonArray a : doc["a"].as<JsonArray>()) {
        if (agentCount == MAX_AGENTS) break;
        const char *s = a[2] | "u";
        agents[agentCount++] = {String((const char *)(a[0] | "?")), String((const char *)(a[1] | "")), s[0], (a[3] | 0) != 0, String((const char *)(a[4] | ""))};
      }
    }
    selected = constrain((int)(doc["sel"] | selected), 0, max(0, agentCount - 1));
    voice = String((const char *)(doc["v"] | "idle"));
    text = String((const char *)(doc["txt"] | ""));
    pet = constrain((int)(doc["pet"] | 0), 0, (int)hud::GHOST);
    replyPage = String((const char *)(doc["rp"] | ""));
    static String shown;
    String now = voice + "/" + String(doc["pg"] | 0) + "/" + String(selected) + (agentCount ? agents[selected].status : ' ');
    if (now != shown) shown = now, touchedAt = millis();
    level = constrain((int)(doc["lvl"] | 0), 0, 100);
    page = doc["pg"] | 0;
    volume = doc["vol"] | 0;
    dotCount = constrain((int)(doc["dots"] | 4), 1, 8);
    dotIndex = doc["di"] | 0;
    if (doc["li"].is<JsonObject>())
      light = {doc["li"]["ok"] | false, doc["li"]["on"] | false, doc["li"]["p"] | 0, doc["li"]["c"] | 0xFFFFFFu};
    if (doc["us"].is<JsonArray>()) {
      JsonArray u = doc["us"];
      usage = {String((const char *)(u[0] | "")), String((const char *)(u[2] | "")), String((const char *)(u[3] | "")),
               String((const char *)(u[4] | "")), constrain((int)(u[1] | -1), -1, 100)};
    }
    if (doc["st"].is<JsonArray>()) {
      JsonArray s = doc["st"];
      setting = {String((const char *)(s[0] | "")), String((const char *)(s[1] | "")), s[2] | 0, s[3] | 0, s[4] | 0};
    }
    if (doc["pr"].is<JsonObject>()) {
      JsonObject p = doc["pr"];
      job.name = p["n"] | "";
      job.a = p["a"] | "";
      job.b = p["b"] | "";
      job.c = p["c"] | "";
      job.percent = p["p"] | 0;
      job.status = (p["s"] | "r")[0];
    }
    speakerMuted = doc["vm"] | false;
    micMuted = doc["mm"] | false;
    lightsOff = doc["dark"] | false;
    dimmed = doc["dim"] | false;
    if (doc["rot"].is<int>() && (doc["rot"].as<int>() / 90 & 3) != turned) {
      turned = doc["rot"].as<int>() / 90 & 3;
      turnedAt = millis();
      hud::turn(turned);
    }
    brightness = constrain((int)(doc["bl"] | 60), 5, 100);
    choice = doc["ci"] | 0;
    clipped = doc["clip"] | false;
    plain = doc["plain"] | false;
    optionCount = 0;
    for (JsonVariant o : doc["opt"].as<JsonArray>())
      if (optionCount < 8) options[optionCount++] = o.as<String>();
    if (doc["absent"].is<int>()) absentAfter = max(5, doc["absent"].as<int>()) * 1000UL;
    if (doc["nudge"] | false) wakeUntil = millis() + 15000;
    dirty = true;
    xSemaphoreGive(state);
}

void readLink() {
  static String line;
  for (int b; (b = usb.read()) >= 0;) {
    char c = b;
    if (c == '\n') {
      handleLine(line, false);
      line = "";
    } else if (line.length() < 6000) line += c;
  }
  String secure = wifi.poll();
  if (secure.length()) handleLine(secure, true);
}

// Breaks s into at most maxLines rows (up to 6) and returns how many it took.
static int wrap(const String &s, String *rows, int maxW, int maxLines, const hud::Face &face) {
  String line;
  int start = 0, lines = 0;
  while (start < (int)s.length() && lines < maxLines) {
    int sp = s.indexOf(' ', start);
    if (sp < 0) sp = s.length();
    String word = s.substring(start, sp);
    String trial = line.length() ? line + " " + word : word;
    if (hud::width(trial, face) > maxW && line.length()) {
      bool last = lines == maxLines - 1;
      rows[lines++] = last ? line + "..." : line;
      line = word;
    } else {
      line = trial;
    }
    while (line.length() > 1 && hud::width(line, face) > maxW) line.remove(line.length() - 1);  // one very long word
    start = sp + 1;
  }
  if (line.length() && lines < maxLines) rows[lines++] = line;
  return lines;
}
// From y down, or with centered, around it.
static void wrapped(const String &s, int y, int maxW, int maxLines, const hud::Face &face = hud::M, int pitch = 29, bool centered = false) {
  String rows[6];
  int n = wrap(s, rows, maxW, maxLines, face);
  if (centered) y -= pitch * (n - 1) / 2;
  for (int i = 0; i < n; i++) hud::write(rows[i], CX, y + pitch * i, face, hud::WHITE);
}

// Small spaced capitals, closed up where the round screen is narrow.
static void caps(String s, int y, uint32_t c) {
  s.toUpperCase();
  int room = 2 * sqrtf(148 * 148 - (y - CY) * (y - CY)), track = 2;
  while (track > 0 && hud::width(s, hud::XS, track) > room) track--;
  hud::write(hud::fit(s, room, hud::XS), CX, y, hud::XS, c, track);
}
static void hint(const String &s, int y = 268) { caps(s, y, hud::DIM); }
// Reminders show for a few seconds after the screen changes, then fade to leave room.
static float reminding() { return constrain((5000 - (float)(millis() - touchedAt)) / 800, 0.0f, 1.0f); }
static void tip(const String &s, int y = 276) {
  float k = reminding();
  if (k > 0) caps(s, y, scale(hud::DIM, k));
}
// What turning and pressing do here, each a sign and a word; "" for nothing.
static void controls(String turning, String pressing, int y = 276, float k = 1) {
  if (k <= 0) return;
  turning.toUpperCase();
  pressing.toUpperCase();
  const int sign = 24, gap = turning.length() && pressing.length() ? 18 : 0;
  int a = turning.length() ? sign + hud::width(turning, hud::XS, 1) : 0,
      b = pressing.length() ? sign + hud::width(pressing, hud::XS, 1) : 0, x = CX - (a + gap + b) / 2;
  uint32_t mark = scale(hud::ICE, k), word = scale(hud::DIM, k);
  if (a) {
    hud::turnSign(x + 8, y, mark);
    hud::write(turning, x + (sign + a) / 2, y, hud::XS, word, 1);
  }
  x += a + gap;
  if (b) {
    hud::pressSign(x + 8, y, mark);
    hud::write(pressing, x + (sign + b) / 2, y, hud::XS, word, 1);
  }
}

static uint32_t printColor() {
  switch (job.status) {
    case 'p': return 0xFFA51F;
    case 'f': return job.a == "Finished" ? 0x35D07F : 0xFF4D5E;
    case 'o': return 0x5A646F;
    default: return 0x2FD6C3;
  }
}

static void drawAgent(float t) {
  const Agent &a = agents[selected];
  uint32_t c = rgb(a.status);
  int y = pet ? 144 : 118;
  if (pet) hud::pet(pet, 88, 0.8f, a.status, a.trusted, t, c);
  if (hud::width(a.name, hud::M) <= 264) {
    hud::write(a.name, CX, y, hud::M, hud::WHITE);
  } else {
    wrapped(a.name, y - 11, 264, 2, hud::M, 27);
    y += 16;
  }
  y += 36;
  if (a.status == 'b') hud::tag(label('b'), y, c, true);
  else hud::write(label(a.status), CX, y, hud::S, c, 2);
  y += 29;
  String host = a.host, rest = String(a.trusted ? "  auto" : "") + (a.info.length() ? "  " + a.info : "");
  if ((host + rest).length() > 26) host.replace("T3 Code - ", "T3 - ");  // keep room for the time
  caps(host + rest, y, hud::DIM);

  if (reminding() > 0) {  // shares its row with the counts
    controls(agentCount > 1 ? "Agent" : "", a.status == 'b' ? "Answer" : a.status == 'p' ? "Prompts" : "Reply", 258, reminding());
    tip("Hold to talk", 282);
    return;
  }
  // How many need you, work or are done; the ring shows which. Pointless with one agent.
  int n[3] = {0, 0, 0}, kinds = 0;
  const char keys[3] = {'b', 'w', 'd'};
  for (int i = 0; i < agentCount; i++)
    for (int k = 0; k < 3; k++) n[k] += agents[i].status == keys[k];
  for (int k = 0; k < 3; k++) kinds += n[k] > 0;
  if (n[0] + n[1] + n[2] > 1) {
    int x = CX - (kinds - 1) * 34;
    for (int k = 0; k < 3; k++) {
      if (!n[k]) continue;
      hud::dot(x - 14, 260, 10, rgb(keys[k]));
      hud::write(String(n[k]), x + 13, 260, hud::M, hud::WHITE);
      x += 68;
    }
  }
}

static void drawUsage() {
  hud::write(usage.percent < 0 ? String("--") : String(usage.percent) + "%", CX, 128, hud::L, hud::WHITE);
  caps(usage.label, 184, hud::ICE);
  hud::write(hud::fit(usage.reset, 264, hud::S), CX, 210, hud::S, hud::DIM);
  hud::write(hud::fit(usage.other, 250, hud::M), CX, 246, hud::M, hud::ICE);
  if (reminding() > 0 && usage.other.length()) controls("Next limit", "", 276, reminding());
  else caps(usage.note, 276, hud::DIM);
}

static void drawPrint() {
  hud::write(hud::fit(job.name, 210, hud::S), CX, 78, hud::S, hud::DIM);
  hud::write(String(job.percent) + "%", CX, 132, hud::L, hud::WHITE);
  hud::write(hud::fit(job.a, 270, hud::M), CX, 190, hud::M, printColor());
  hud::write(hud::fit(job.b, 264, hud::S), CX, 226, hud::S, hud::ICE);
  hint(job.c, 272);
}

static void drawSettings() {
  // Closed, the knob moves between settings; open, between this one's options, in a solid box.
  bool open = setting.open;
  caps(open ? setting.name : String("Settings"), 72, open ? hud::ICE : hud::DIM);
  if (!open) hud::write(hud::fit(setting.name, 270, hud::M), CX, 124, hud::M, hud::WHITE);
  int y = open ? 152 : 184;
  hud::panel(CX, y, 268, 54, 20, hud::ICE, open ? 1 : 0.14f, 1.5f);
  bool wide = hud::width(setting.value, hud::M) > 236;
  hud::write(hud::fit(setting.value, 236, wide ? hud::S : hud::M), CX, y, wide ? hud::S : hud::M, open ? 0x000000 : hud::ICE);
  if (open) hud::write(setting.open == 2 ? "Current choice" : "Not saved", CX, 204, hud::S, hud::DIM);
  caps(String(setting.index) + " of " + String(setting.count), 238, hud::DIM);
  controls(open ? "Option" : "Browse", !open ? "Change" : setting.open == 2 ? "Close" : "Save", 272);
  if (open) {
    hud::swipeSign(CX - 50, 300, -1, hud::ICE);
    hud::write("CANCEL", CX, 300, hud::XS, hud::DIM, 1);
    hud::swipeSign(CX + 50, 300, 1, hud::ICE);
  }
}

static void drawPage() {
  uint32_t off = 0x5A7885;
  String big;
  if (page == P_VOLUME) {
    big = String(volume) + "%";
    caps(speakerMuted ? "Sound muted" : "Volume", 206, speakerMuted ? off : hud::ICE);
    controls("Level", speakerMuted ? "Unmute" : "Mute", 272, reminding());
  } else if (page == P_LIGHTS) {
    big = !light.ok ? String("--") : (light.on ? String(light.percent) + "%" : String("Off"));
    caps("Lights", 206, light.ok ? hud::ICE : off);
    if (!light.ok) hint("Lights offline");
    else controls("Level", light.on ? "Off" : "On", 272, reminding());
  } else {
    big = String(brightness) + "%";
    caps("Brightness", 206, hud::ICE);
    hud::write(overWifi ? "Wi-Fi " + wifi.ip() : String("USB"), CX, 240, hud::S, hud::DIM);
    if (radar.fitted())  // an optional part
      hud::write(radar.present ? "Present, " + String(radar.cm) + " cm" : String("No one detected"), CX, 264, hud::S, hud::DIM);
    controls("Level", "", 284, reminding());
  }
  hud::write(big, CX, 148, hud::L, page == P_LIGHTS && !light.ok ? off : hud::WHITE);
}

// Composes the picture; the caller sends it to the panel.
void draw() {
  float t = millis() / 1000.0f;
  hud::wanted = 0;
  hud::ring(155, 1, 0, 360, hud::FAINT);

  if (!linked()) {
    hud::drawStill();
    hud::write("AGENT DIAL", CX, 160, hud::M, hud::WHITE, 3);
    hint(everLinked ? "Disconnected" : "Waiting for app", 200);
    return;
  }

  bool gauge = voice == "idle" && page != P_AGENTS, working = false;
  int v = 0;
  if (gauge) {
    uint32_t c = 0x5A7885;
    switch (page) {
      case P_VOLUME: v = volume; c = speakerMuted ? c : 0x6CCBFF; break;
      case P_MIC: v = 100; c = micMuted ? 0xFF3B4E : 0x3DF08A; break;
      case P_DIAL: v = brightness; c = 0xFFD27A; break;
      case P_LIGHTS: v = light.ok && light.on ? light.percent : 0; c = light.color; break;
      case P_SETTINGS: v = setting.count > 1 ? (setting.index - 1) * 100 / (setting.count - 1) : 0; c = hud::ICE; break;
      case P_USAGE: v = max(0, usage.percent); c = v >= 90 ? 0xFF4D5E : v >= 70 ? 0xFFA51F : 0x6CCBFF; break;
      case P_PRINT: v = job.percent; c = printColor(); break;
    }
    hud::gauge(v, c);
  } else if (agentCount) {  // one segment per agent, starting at 12 o'clock
    float step = 360.0f / agentCount, gap = agentCount > 1 ? 4 : 0;
    for (int i = 0; i < agentCount; i++) {
      bool on = i == selected && voice == "idle";
      hud::ring(170, on ? 13 : 5, 270 + i * step + gap / 2, step - gap, rgb(agents[i].status));
      working |= agents[i].status == 'w';
    }
  }
  hud::drawStill();
  if (gauge && page != P_MIC && (page != P_LIGHTS || light.ok)) hud::knob(v);
  if (working && voice == "idle") hud::arc({155, 2, fmodf(t * 30, 360), 40, rgb('w')});  // work is under way

  if (voice == "listen") {
    hud::reactor(132, 48 + level * 0.14f, t * (1 + level / 40.0f), 0xFF3B4E, level / 100.0f);
    caps("Listening", 220, 0xFF7C87);
    hint("Release to finish");
  } else if (voice == "think") {
    hud::spinner(138, t, hud::ICE);
    caps(text.length() ? text : String("Transcribing"), 220, hud::WHITE);
  } else if (voice == "confirm") {
    if (agentCount) {
      caps("Send to", 54, hud::DIM);
      hud::write(hud::fit(agents[selected].name, 222, hud::S), CX, 78, hud::S, rgb('p'));
    }
    wrapped(text, 178, 270, 6, hud::M, 27, true);
    controls("", "Send", 264);
    controls("Twice to cancel", "", 286);
  } else if (voice == "reply" && !optionCount) {
    if (agentCount) hud::write(hud::fit(agents[selected].name, 190, hud::S), CX, 58, hud::S, hud::ICE);
    wrapped(text, 170, 268, 6, hud::M, 29, true);
    caps(replyPage, 266, hud::DIM);
    if (!plain) controls("More", "Open", 290, reminding());
  } else if (voice == "answer" || voice == "reply") {
    bool asked = voice == "answer";
    uint32_t c = asked ? rgb('b') : hud::ICE;
    int y = text.length() ? 238 : 172;  // a plain list sits in the middle
    if (agentCount) hud::write(hud::fit(agents[selected].name, 190, hud::S), CX, y == 172 ? 96 : 58, hud::S, c);
    wrapped(text, 88, 262, clipped ? 5 : 6, hud::S, 21);
    if (clipped) caps("More on screen", 196, rgb('b'));
    hud::panel(CX, y, 276, 56, 20, c, 0.14f, 1.5f);
    if (choice >= 0 && choice < optionCount) {
      if (hud::width(options[choice], hud::M) <= 248) hud::write(options[choice], CX, y, hud::M, hud::WHITE);
      else wrapped(options[choice], y - 11, 248, 2, hud::S, 22);
    }
    if (y == 172) caps(replyPage, y + 48, hud::DIM);
    controls("Choose", "Select", y == 172 ? 256 : 286);
  } else if (voice == "sent" || voice == "error") {
    bool ok = voice == "sent";
    String rows[6];
    int y = 154 - 29 * (max(1, wrap(text, rows, 270, 3, hud::M)) - 1) / 2;  // the two together sit in the middle
    hud::tag(ok ? "SENT" : "PROBLEM", y, ok ? rgb('d') : 0xFF4D5E, !ok);
    wrapped(text, y + 52, 270, 3);
  } else if (page == P_MIC) {
    hud::reactor(132, 52, t * 0.5f, micMuted ? 0xFF3B4E : 0x3DF08A, micMuted ? 0.1f : 0.7f);
    caps(micMuted ? "Mic muted" : "Mic on", 216, micMuted ? 0xFF7C87 : 0x3DF08A);
    controls("", micMuted ? "Unmute" : "Mute", 272, reminding());
  } else if (page == P_SETTINGS) {
    drawSettings();
  } else if (page == P_USAGE) {
    drawUsage();
  } else if (page == P_PRINT) {
    drawPrint();
  } else if (gauge) {
    drawPage();
  } else if (!agentCount) {
    hud::write("No agents", CX, 170, hud::M, hud::WHITE);
  } else {
    drawAgent(t);
  }
  float k = reminding();
  if (voice == "idle" && k > 0 && !(page == P_SETTINGS && setting.open)) {
    int side = dotCount * 8 + 14;
    hud::swipeSign(CX - side, 306, -1, scale(hud::ICE, k));
    hud::swipeSign(CX + side, 306, 1, scale(hud::ICE, k));
    for (int i = 0; i < dotCount; i++) {
      bool on = i == dotIndex;
      int x = CX - dotCount * 8 + i * 16 + 8;
      if (on) hud::panel(x, 306, 14, 5, 2.5f, hud::WHITE, k);
      else hud::dot(x, 306, 2, scale(0x4F6C79, k));
    }
  }
}

void drawLeds() {
  float t = millis() / 1000.0f;
  bool blocked = false, working = false, done = false;
  for (int i = 0; i < agentCount; i++) {
    blocked |= agents[i].status == 'b';
    working |= agents[i].status == 'w';
    done |= agents[i].status == 'd';
  }
  for (int i = 0; i < LED_COUNT; i++) {
    uint32_t c = 0;
    if (!linked()) c = 0;
    else if (voice == "listen") c = scale(0xFF2030, 0.3f + level / 145.0f);
    else if (voice == "confirm") c = scale(rgb('p'), 0.5f);
    else if (blocked) c = scale(rgb('b'), 0.35f + 0.35f * sinf(t * 4));
    else if (working) {
      float d = fmodf(i - t * 6 + LED_COUNT * 1000.0f, LED_COUNT);
      c = scale(rgb('w'), max(0.04f, 0.7f - d * 0.2f));
    } else if (done) c = scale(rgb('d'), 0.35f);
    if (lightsOff || (asleep() && !blocked)) c = 0;
    leds.setPixelColor((i + turned * LED_COUNT / 4) % LED_COUNT, c);
  }
  leds.show();
}

// Messages, touch and knob events, on the other core from drawing.
void linkTask(void *) {
  static const char *names[] = {"cw", "ccw", "down", "up", "hold", "click", "next", "prev"};
  bool held = false;
  uint32_t lastHeld = 0, previous = millis();
  for (;;) {
    worst.input = max(worst.input, (uint32_t)(millis() - previous));
    previous = millis();
    {
      Timed t(worst.link);
      readLink();
    }
    {
      Timed t(worst.touch);
      pollTouch();
    }
    radar.poll();
    if (turned != turnedSaved && millis() - turnedAt > 5000) {  // for next time; not each one tried
      Preferences p;
      p.begin("screen", false);
      p.putInt("turned", turnedSaved = turned);
      p.end();
    }
    Event e;
    uint32_t now = millis();
    while (xQueueReceive(events, &e, 0) == pdTRUE) {
      // Unheard input is dropped, not saved up to act later.
      if (linked()) emit(String("{\"e\":\"") + names[e] + "\"}");
      if (e == EV_DOWN || e == EV_UP || e == EV_HOLD) held = e != EV_UP;
      lastHeld = lastInput = now;
    }
    // Heartbeat while pressed, so a lost "up" can never leave the mic open.
    if (held && now - lastHeld >= 200) {
      lastHeld = now;
      if (linked()) emit("{\"e\":\"held\"}");
    }
    vTaskDelay(1);
  }
}

void setup() {
  radar.port.setRxBufferSize(512);
  radar.port.begin(256000, SERIAL_8N1, PIN_RADAR_RX, -1);
  usb.begin();

  for (int p : {PIN_LCD_PWR_A, PIN_LCD_PWR_B, PIN_LED_PWR}) {
    pinMode(p, OUTPUT);
    digitalWrite(p, HIGH);
  }
  pinMode(PIN_POWER_LIGHT, OUTPUT);
  digitalWrite(PIN_POWER_LIGHT, LOW);
  pinMode(PIN_ENC_A, INPUT);
  pinMode(PIN_ENC_B, INPUT);
  pinMode(PIN_SWITCH, INPUT_PULLUP);
  delay(50);

  gfx.init();
  gfx.fillScreen(TFT_BLACK);
  canvas.setPsram(true);
  canvas.setColorDepth(16);
  spriteOk = canvas.createSprite(W, H) != nullptr;
  hud::begin(&canvas);
  Preferences p;
  p.begin("screen", true);
  turned = turnedSaved = p.getInt("turned", 2) & 3;
  p.end();
  hud::turn(turned);

  Wire.setPins(PIN_TOUCH_SDA, PIN_TOUCH_SCL);
  Wire.begin();
  Wire.setTimeOut(20);
  touch.begin(mode_touch);
  Wire1.begin(PIN_EXT_SDA, PIN_EXT_SCL);
  Wire1.setTimeOut(20);
  pinMode(PIN_CHARGING, INPUT_PULLUP);
  leds.begin();
  leds.setBrightness(40);
  leds.clear();
  leds.show();
  ledcAttach(PIN_BACKLIGHT, 5000, 8);
  ledcWrite(PIN_BACKLIGHT, 150);
  wifi.begin();

  state = xSemaphoreCreateMutex();
  events = xQueueCreate(32, sizeof(Event));
  knobLast = knobPhase();
  attachInterrupt(PIN_ENC_A, knobMoved, CHANGE);
  attachInterrupt(PIN_ENC_B, knobMoved, CHANGE);
  xTaskCreatePinnedToCore(inputTask, "input", 3072, nullptr, 3, nullptr, 0);
  xTaskCreatePinnedToCore(linkTask, "link", 12288, nullptr, 2, nullptr, 0);
  usb.printf("{\"e\":\"hello\",\"fw\":\"%s\"}\n", FW_VERSION);
}

// The rings always turn while the screen is lit and linked.
static bool animated() { return linked() && !asleep(); }

// Only draws. Everything that must respond quickly runs in linkTask.
void loop() {
  static uint32_t lastTick = 0, lastDraw = 0;
  static bool wasLinked = false;
  uint32_t now = millis();
  worst.loop = max(worst.loop, now - lastTick);
  if (linked() != wasLinked) {
    wasLinked = !wasLinked;
    dirty = true;
  }
  if ((dirty && now - lastDraw >= 25) || now - lastTick >= 60) {
    lastTick = now;
    xSemaphoreTake(state, portMAX_DELAY);
    bool redraw = dirty || animated() || now - lastDraw >= 500;
    dirty = false;
    if (redraw) {
      Timed t(worst.draw);
      draw();
    }
    {
      Timed t(worst.leds);
      drawLeds();
    }
    bool dark = asleep();
    xSemaphoreGive(state);
    if (redraw) {
      Timed t(worst.show);
      lastDraw = now;
      canvas.pushSprite(0, 0);
      frames++;
    }
    static int lit = 150;
    int want = dark ? 0 : (dimmed && page != P_DIAL ? min(brightness, 10) : brightness) * 255 / 100;
    lit += constrain(want - lit, -12, 40);  // fade out gently, wake fast
    ledcWrite(PIN_BACKLIGHT, lit);
  }
  delay(1);
}
