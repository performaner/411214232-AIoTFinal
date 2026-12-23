// AI 上台報告教練：微控制器端。
// Linux 端透過 Bridge 傳來畫面與顏色，這裡負責顯示在 LED 矩陣、LED3 和 LED4。

#include <Arduino_RouterBridge.h>
#include <Arduino_LED_Matrix.h>
#include <vector>

Arduino_LED_Matrix matrix;

const size_t FRAME_SIZE = 8 * 13;

// frame：104 個亮度值 (0 到 7)，由左到右、由上到下。
void draw(std::vector<uint8_t> frame) {
  if (frame.size() != FRAME_SIZE) return;
  matrix.draw(frame.data());
}

// LED3 顯示時間狀態，可調亮度 (0 到 255)。
void set_time_led(int r, int g, int b) {
  analogWrite(LED3_R, r);
  analogWrite(LED3_G, g);
  analogWrite(LED3_B, b);
}

// LED4 顯示表現狀態，只能開或關，而且是低電位點亮。
void set_status_led(bool r, bool g, bool b) {
  digitalWrite(LED4_R, r ? LOW : HIGH);
  digitalWrite(LED4_G, g ? LOW : HIGH);
  digitalWrite(LED4_B, b ? LOW : HIGH);
}

void setup() {
  matrix.begin();
  matrix.setGrayscaleBits(3);
  matrix.clear();

  pinMode(LED4_R, OUTPUT);
  pinMode(LED4_G, OUTPUT);
  pinMode(LED4_B, OUTPUT);
  set_time_led(0, 0, 0);
  set_status_led(false, false, false);

  Bridge.begin();
  Bridge.provide("draw", draw);
  Bridge.provide("set_time_led", set_time_led);
  Bridge.provide("set_status_led", set_status_led);
}

void loop() {}
