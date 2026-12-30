// Encrypted Wi-Fi link. The PC connects to the dial; both prove they hold the
// pairing key sent over USB, and every message is AES-256-GCM with a counter.
//   PC   -> "ADL1" + 16 random bytes
//   dial -> 16 random bytes
//   both -> [length:2][ciphertext + 16-byte tag], keys fresh per connection
#pragma once
#include <ESPmDNS.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_random.h>
#include <mbedtls/gcm.h>
#include <mbedtls/md.h>

class SecureLink {
  static constexpr uint16_t PORT = 7333;
  static constexpr size_t MAX_FRAME = 6000;
  WiFiServer server{PORT};
  WiFiClient client;
  uint8_t psk[32], keyIn[32], keyOut[32];
  uint64_t countIn = 0, countOut = 0;
  bool paired = false, serving = false, greeted = false, trusted = false;
  uint32_t since = 0, lastGood = 0;
  uint8_t buf[MAX_FRAME + 2], plain[MAX_FRAME + 1];
  size_t have = 0;

  static bool unhex(const String &s, uint8_t *out, size_t n) {
    if (s.length() != n * 2) return false;
    for (size_t i = 0; i < n; i++) {
      char b[3] = {s[i * 2], s[i * 2 + 1], 0}, *end;
      out[i] = strtoul(b, &end, 16);
      if (*end) return false;
    }
    return true;
  }

  void derive(const char *tag, const uint8_t *nPc, const uint8_t *nDial, uint8_t *out) {
    uint8_t msg[40];
    memcpy(msg, tag, 8);
    memcpy(msg + 8, nPc, 16);
    memcpy(msg + 24, nDial, 16);
    mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), psk, 32, msg, sizeof(msg), out);
  }

  static void nonce(uint64_t n, uint8_t *iv) {
    memset(iv, 0, 12);
    for (int i = 0; i < 8; i++) iv[11 - i] = n >> (8 * i);
  }

  void drop() {
    client.stop();
    greeted = trusted = false;
    have = 0;
    countIn = countOut = 0;
  }

public:
  void begin() {
    Preferences p;
    p.begin("dial", true);
    String ssid = p.getString("ssid", ""), pass = p.getString("pass", "");
    paired = unhex(p.getString("key", ""), psk, 32);
    p.end();
    if (ssid.isEmpty() || !paired) return;
    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.setHostname("agent-dial");
    WiFi.setAutoReconnect(true);
    WiFi.begin(ssid.c_str(), pass.c_str());
  }

  // Called only for messages that arrived over USB.
  bool provision(const String &ssid, const String &pass, const String &key) {
    uint8_t test[32];
    if (ssid.length() && !unhex(key, test, 32)) return false;
    drop();
    if (serving) {
      server.end();
      MDNS.end();
      serving = false;
    }
    WiFi.disconnect(true);
    Preferences p;
    p.begin("dial", false);
    if (ssid.isEmpty()) {
      p.clear();
      paired = false;
    } else {
      p.putString("ssid", ssid);
      p.putString("pass", pass);
      p.putString("key", key);
    }
    p.end();
    begin();
    return true;
  }

  bool up() const { return WiFi.status() == WL_CONNECTED; }
  bool linked() const { return trusted; }
  String ip() const { return up() ? WiFi.localIP().toString() : String(); }

  void send(const String &line) {
    if (!trusted || line.length() > 1024) return;
    static uint8_t out[1024 + 18];
    uint8_t iv[12];
    size_t n = line.length();
    nonce(countOut++, iv);
    out[0] = (n + 16) >> 8;
    out[1] = (n + 16) & 255;
    mbedtls_gcm_context g;
    mbedtls_gcm_init(&g);
    mbedtls_gcm_setkey(&g, MBEDTLS_CIPHER_ID_AES, keyOut, 256);
    int bad = mbedtls_gcm_crypt_and_tag(&g, MBEDTLS_GCM_ENCRYPT, n, iv, 12, nullptr, 0,
                                        (const uint8_t *)line.c_str(), out + 2, 16, out + 2 + n);
    mbedtls_gcm_free(&g);
    if (bad || client.write(out, n + 18) != n + 18) drop();
  }

  // Returns one decrypted message, or an empty string.
  String poll() {
    if (!paired || !up()) return "";
    if (!serving) {
      server.begin();
      server.setNoDelay(true);
      MDNS.begin("agent-dial");
      MDNS.addService("agent-dial", "tcp", PORT);
      serving = true;
    }
    uint32_t now = millis();
    // Strangers get three seconds; a silent PC gets eight.
    if (client && (!client.connected() || now - (trusted ? lastGood : since) > (trusted ? 8000 : 3000))) drop();
    if (!client) {
      client = server.accept();
      if (!client) return "";
      client.setNoDelay(true);
      since = now;
    }
    while (client.available() && have < sizeof(buf)) {
      size_t want = !greeted ? 20 : (have < 2 ? 2 : 2 + ((buf[0] << 8) | buf[1]));
      if (greeted && have >= 2 && (want < 18 || want > sizeof(buf))) {
        drop();
        return "";
      }
      if (have < want) {
        int r = client.read(buf + have, want - have);
        if (r <= 0) return "";
        have += r;
        if (have < want || (greeted && want == 2)) continue;
      }
      have = 0;
      if (!greeted) {
        uint8_t mine[16];
        if (memcmp(buf, "ADL1", 4)) {
          drop();
          return "";
        }
        esp_fill_random(mine, 16);
        derive("pc->dial", buf + 4, mine, keyIn);
        derive("dial->pc", buf + 4, mine, keyOut);
        client.write(mine, 16);
        greeted = true;
        continue;
      }
      size_t n = want - 18;
      uint8_t iv[12];
      nonce(countIn, iv);
      mbedtls_gcm_context g;
      mbedtls_gcm_init(&g);
      mbedtls_gcm_setkey(&g, MBEDTLS_CIPHER_ID_AES, keyIn, 256);
      int bad = mbedtls_gcm_auth_decrypt(&g, n, iv, 12, nullptr, 0, buf + 2 + n, 16, buf + 2, plain);
      mbedtls_gcm_free(&g);
      if (bad) {
        drop();
        return "";
      }
      countIn++;
      trusted = true;
      lastGood = now;
      plain[n] = 0;
      return String((const char *)plain);
    }
    return "";
  }
};
