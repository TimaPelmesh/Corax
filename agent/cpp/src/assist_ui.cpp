#include "assist_ui.hpp"

#include "util.hpp"

#include <windows.h>
#include <objidl.h>
#include <gdiplus.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <string>

#pragma comment(lib, "gdiplus.lib")
#pragma comment(lib, "msimg32.lib")

namespace {

constexpr UINT kAssistClick = WM_APP + 41;
constexpr UINT_PTR kAnimTimer = 1;
constexpr UINT kAnimMs = 16;

enum class Phase { Intro, Live, Outro };

struct Ui {
  HWND hwnd = nullptr;
  HWND tray = nullptr;
  std::wstring admin;
  int width = 0;
  int height = 0;
  float scale = 1.f;
  ULONG_PTR gdiplus = 0;
  bool gdiplus_ready = false;
  RECT end_rc{};
  RECT card_rc{};
  Phase phase = Phase::Intro;
  DWORD phase_started = 0;
  float progress = 0.f;
  bool hangup_sent = false;
  bool closing = false;
};

Ui g;

int sx(int value) { return std::max(1, static_cast<int>(value * g.scale + 0.5f)); }

float dpi_scale() {
  using GetDpiFn = UINT(WINAPI*)();
  if (HMODULE user = GetModuleHandleW(L"user32.dll")) {
    if (auto fn = reinterpret_cast<GetDpiFn>(GetProcAddress(user, "GetDpiForSystem"))) {
      const UINT dpi = fn();
      if (dpi >= 96) return static_cast<float>(dpi) / 96.f;
    }
  }
  return 1.f;
}

float clampf(float v, float lo, float hi) { return std::max(lo, std::min(hi, v)); }

float ease_out_cubic(float t) {
  t = clampf(t, 0.f, 1.f);
  const float u = 1.f - t;
  return 1.f - u * u * u;
}

float ease_in_cubic(float t) {
  t = clampf(t, 0.f, 1.f);
  return t * t * t;
}

float ease_out_back(float t) {
  t = clampf(t, 0.f, 1.f);
  const float c1 = 1.70158f;
  const float c3 = c1 + 1.f;
  return 1.f + c3 * std::pow(t - 1.f, 3.f) + c1 * std::pow(t - 1.f, 2.f);
}

void ensure_gdiplus() {
  if (g.gdiplus_ready) return;
  Gdiplus::GdiplusStartupInput input;
  if (Gdiplus::GdiplusStartup(&g.gdiplus, &input, nullptr) == Gdiplus::Ok) g.gdiplus_ready = true;
}

void add_round(Gdiplus::GraphicsPath& path, const Gdiplus::RectF& rect, float radius) {
  const float d = std::min(radius * 2.f, std::min(rect.Width, rect.Height));
  path.Reset();
  if (d <= 1.f) {
    path.AddRectangle(rect);
    path.CloseFigure();
    return;
  }
  path.AddArc(rect.X, rect.Y, d, d, 180.f, 90.f);
  path.AddArc(rect.GetRight() - d, rect.Y, d, d, 270.f, 90.f);
  path.AddArc(rect.GetRight() - d, rect.GetBottom() - d, d, d, 0.f, 90.f);
  path.AddArc(rect.X, rect.GetBottom() - d, d, d, 90.f, 90.f);
  path.CloseFigure();
}

void fill_round(Gdiplus::Graphics& gfx, const Gdiplus::RectF& rect, float radius, const Gdiplus::Color& color) {
  Gdiplus::GraphicsPath path;
  add_round(path, rect, radius);
  Gdiplus::SolidBrush brush(color);
  gfx.FillPath(&brush, &path);
}

void draw_string(Gdiplus::Graphics& gfx, const std::wstring& text, const Gdiplus::RectF& rect,
                 const Gdiplus::Font& font, const Gdiplus::Color& color,
                 Gdiplus::StringAlignment align = Gdiplus::StringAlignmentNear) {
  Gdiplus::StringFormat format;
  format.SetAlignment(align);
  format.SetLineAlignment(Gdiplus::StringAlignmentCenter);
  format.SetTrimming(Gdiplus::StringTrimmingEllipsisCharacter);
  format.SetFormatFlags(Gdiplus::StringFormatFlagsNoWrap);
  Gdiplus::SolidBrush brush(color);
  gfx.DrawString(text.c_str(), static_cast<INT>(text.size()), &font, rect, &format, &brush);
}

BYTE mul_alpha(BYTE a, float factor) {
  return static_cast<BYTE>(clampf(static_cast<float>(a) * factor, 0.f, 255.f) + 0.5f);
}

Gdiplus::Color with_alpha(BYTE a, BYTE r, BYTE gcol, BYTE b, float factor = 1.f) {
  return Gdiplus::Color(mul_alpha(a, factor), r, gcol, b);
}

void destroy_now() {
  if (!g.hwnd) return;
  KillTimer(g.hwnd, kAnimTimer);
  const HWND hwnd = g.hwnd;
  g.hwnd = nullptr;
  g.closing = false;
  g.hangup_sent = false;
  g.phase = Phase::Intro;
  g.progress = 0.f;
  // Drop topmost before destroy so the plaque never sticks above apps.
  SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0,
               SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOSENDCHANGING);
  ShowWindow(hwnd, SW_HIDE);
  DestroyWindow(hwnd);
}

void place_window() {
  if (!g.hwnd) return;
  RECT work{};
  SystemParametersInfoW(SPI_GETWORKAREA, 0, &work, 0);
  const int x = work.left + (work.right - work.left - g.width) / 2;
  const int y = work.top + sx(4);
  const HWND z = (g.phase == Phase::Outro) ? HWND_NOTOPMOST : HWND_TOPMOST;
  SetWindowPos(g.hwnd, z, x, y, g.width, g.height, SWP_SHOWWINDOW | SWP_NOACTIVATE | SWP_NOSENDCHANGING);
}

void present() {
  if (!g.hwnd || !g.gdiplus_ready) return;
  const int w = g.width;
  const int h = g.height;
  Gdiplus::Bitmap bmp(w, h, PixelFormat32bppPARGB);
  Gdiplus::Graphics gfx(&bmp);
  gfx.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
  gfx.SetPixelOffsetMode(Gdiplus::PixelOffsetModeHighQuality);
  gfx.SetInterpolationMode(Gdiplus::InterpolationModeHighQualityBicubic);
  gfx.SetTextRenderingHint(Gdiplus::TextRenderingHintClearTypeGridFit);
  gfx.Clear(Gdiplus::Color(0, 0, 0, 0));

  const float margin = static_cast<float>(sx(12));
  const float card_h = static_cast<float>(sx(96));
  const float card_w = static_cast<float>(w) - margin * 2.f;
  const float card_x = margin;
  const float card_y_live = static_cast<float>(h) - card_h - margin * 0.55f;

  float drop_t = 0.f;
  float expand_t = 0.f;
  float plaque_t = 0.f;
  float content_a = 0.f;
  float global_a = 1.f;
  float card_scale = 1.f;

  if (g.phase == Phase::Intro) {
    // 0.00–0.38 fall · 0.38–0.62 splash/expand · 0.62–1.00 morph to plaque
    drop_t = ease_out_cubic(clampf(g.progress / 0.38f, 0.f, 1.f));
    expand_t = ease_out_back(clampf((g.progress - 0.38f) / 0.24f, 0.f, 1.f));
    plaque_t = ease_out_cubic(clampf((g.progress - 0.62f) / 0.38f, 0.f, 1.f));
    content_a = ease_out_cubic(clampf((g.progress - 0.72f) / 0.28f, 0.f, 1.f));
    card_scale = 0.18f + 0.82f * plaque_t;
    if (g.progress < 0.38f) card_scale = 0.12f + 0.08f * drop_t;
    else if (g.progress < 0.62f) card_scale = 0.20f + 0.35f * expand_t;
  } else if (g.phase == Phase::Live) {
    drop_t = expand_t = plaque_t = content_a = 1.f;
    card_scale = 1.f;
  } else {
    // Collapse: plaque → drop → fade (сворачивание, не «залипание» поверх окон).
    const float t = g.progress;
    content_a = 1.f - ease_in_cubic(clampf(t / 0.35f, 0.f, 1.f));
    plaque_t = 1.f - ease_in_cubic(clampf((t - 0.08f) / 0.45f, 0.f, 1.f));
    card_scale = 0.16f + 0.84f * plaque_t;
    expand_t = plaque_t;
    drop_t = 1.f - ease_in_cubic(clampf((t - 0.45f) / 0.55f, 0.f, 1.f));
    global_a = 1.f - ease_in_cubic(clampf((t - 0.55f) / 0.45f, 0.f, 1.f));
  }

  const float land_y = card_y_live + card_h * 0.5f;
  const float start_y = static_cast<float>(sx(8));
  float blob_cx = static_cast<float>(w) * 0.5f;
  float blob_cy = start_y + (land_y - start_y) * (g.phase == Phase::Outro ? drop_t : drop_t);
  if (g.phase == Phase::Outro) {
    blob_cy = land_y - (land_y - start_y) * (1.f - drop_t) * 0.35f;
  }

  // Soft ripples at impact.
  if (g.phase == Phase::Intro && g.progress > 0.34f && g.progress < 0.78f) {
    const float rip = ease_out_cubic(clampf((g.progress - 0.34f) / 0.44f, 0.f, 1.f));
    for (int i = 0; i < 3; ++i) {
      const float lag = clampf(rip - static_cast<float>(i) * 0.12f, 0.f, 1.f);
      if (lag <= 0.f) continue;
      const float radius = static_cast<float>(sx(10)) + lag * static_cast<float>(sx(54 + i * 18));
      const float a = (1.f - lag) * (0.34f - i * 0.08f) * global_a;
      Gdiplus::Pen ring(with_alpha(255, 37, 99, 235, a), 2.f);
      gfx.DrawEllipse(&ring, blob_cx - radius, land_y - radius, radius * 2.f, radius * 2.f);
    }
  }

  // Falling / collapsing drop.
  const bool show_drop =
      (g.phase == Phase::Intro && g.progress < 0.72f) || (g.phase == Phase::Outro && content_a < 0.55f);
  if (show_drop) {
    float drop_r = static_cast<float>(sx(7));
    if (g.phase == Phase::Intro) {
      drop_r = static_cast<float>(sx(6)) + expand_t * static_cast<float>(sx(22));
      if (g.progress < 0.38f) drop_r = static_cast<float>(sx(5)) + drop_t * static_cast<float>(sx(5));
    } else {
      drop_r = static_cast<float>(sx(8)) + plaque_t * static_cast<float>(sx(18));
    }
    const float glow = drop_r * 1.85f;
    Gdiplus::GraphicsPath glow_path;
    glow_path.AddEllipse(blob_cx - glow, blob_cy - glow, glow * 2.f, glow * 2.f);
    Gdiplus::PathGradientBrush glow_brush(&glow_path);
    Gdiplus::Color center = with_alpha(255, 59, 130, 246, 0.55f * global_a);
    Gdiplus::Color edge(0, 59, 130, 246);
    glow_brush.SetCenterColor(center);
    INT count = 1;
    glow_brush.SetSurroundColors(&edge, &count);
    gfx.FillPath(&glow_brush, &glow_path);

    fill_round(gfx, Gdiplus::RectF(blob_cx - drop_r, blob_cy - drop_r, drop_r * 2.f, drop_r * 2.f), drop_r,
               with_alpha(255, 37, 99, 235, global_a));
    // Specular highlight
    const float hi = drop_r * 0.38f;
    fill_round(gfx, Gdiplus::RectF(blob_cx - drop_r * 0.35f, blob_cy - drop_r * 0.45f, hi, hi), hi * 0.5f,
               with_alpha(255, 255, 255, 255, 0.55f * global_a));
  }

  // Plaque card.
  if (card_scale > 0.14f && (plaque_t > 0.02f || g.phase == Phase::Live ||
                             (g.phase == Phase::Intro && g.progress > 0.5f) || g.phase == Phase::Outro)) {
    const float cw = card_w * card_scale;
    const float ch = card_h * (0.55f + 0.45f * std::max(plaque_t, g.phase == Phase::Live ? 1.f : plaque_t));
    const float cx = blob_cx - cw * 0.5f;
    const float cy = (g.phase == Phase::Intro && g.progress < 0.62f)
                         ? (blob_cy - ch * 0.5f)
                         : (card_y_live + (card_h - ch) * 0.5f);
    Gdiplus::RectF card(cx, cy, cw, ch);
    g.card_rc = {static_cast<LONG>(card.X), static_cast<LONG>(card.Y), static_cast<LONG>(card.GetRight()),
                 static_cast<LONG>(card.GetBottom())};
    const float radius = static_cast<float>(sx(16)) * (0.7f + 0.3f * plaque_t);

    fill_round(gfx, Gdiplus::RectF(card.X, card.Y + static_cast<float>(sx(5)), card.Width, card.Height), radius,
               with_alpha(28, 15, 23, 42, global_a));

    Gdiplus::GraphicsPath clip;
    add_round(clip, card, radius);
    Gdiplus::SolidBrush glass(with_alpha(252, 255, 255, 255, global_a));
    gfx.FillPath(&glass, &clip);
    Gdiplus::Pen edge(with_alpha(255, 226, 232, 240, global_a), 1.f);
    gfx.DrawPath(&edge, &clip);

    // Left security accent bar.
    Gdiplus::RectF accent(card.X, card.Y + static_cast<float>(sx(10)), static_cast<float>(sx(3)),
                          card.Height - static_cast<float>(sx(20)));
    fill_round(gfx, accent, static_cast<float>(sx(2)), with_alpha(255, 37, 99, 235, global_a * content_a));

    const float badge = static_cast<float>(sx(36));
    Gdiplus::RectF mark(card.X + static_cast<float>(sx(14)), card.Y + (card.Height - badge) / 2.f, badge, badge);
    fill_round(gfx, mark, static_cast<float>(sx(10)), with_alpha(255, 37, 99, 235, global_a * std::max(0.35f, content_a)));

    Gdiplus::FontFamily family(L"Segoe UI");
    Gdiplus::Font mark_font(&family, static_cast<float>(sx(16)), Gdiplus::FontStyleBold, Gdiplus::UnitPixel);
    Gdiplus::StringFormat center;
    center.SetAlignment(Gdiplus::StringAlignmentCenter);
    center.SetLineAlignment(Gdiplus::StringAlignmentCenter);
    Gdiplus::SolidBrush white(with_alpha(255, 255, 255, 255, global_a * std::max(0.35f, content_a)));
    gfx.DrawString(L"C", -1, &mark_font, mark, &center, &white);

    if (content_a > 0.02f) {
      Gdiplus::Font label(&family, static_cast<float>(sx(11)), Gdiplus::FontStyleRegular, Gdiplus::UnitPixel);
      Gdiplus::Font name_font(&family, static_cast<float>(sx(15)), Gdiplus::FontStyleBold, Gdiplus::UnitPixel);
      Gdiplus::Font secure(&family, static_cast<float>(sx(10)), Gdiplus::FontStyleRegular, Gdiplus::UnitPixel);
      Gdiplus::Font btn(&family, static_cast<float>(sx(12)), Gdiplus::FontStyleBold, Gdiplus::UnitPixel);

      const int btn_w = sx(112);
      const int btn_h = sx(32);
      const int btn_x = static_cast<int>(card.GetRight()) - sx(14) - btn_w;
      const int btn_y = static_cast<int>(card.Y + (card.Height - static_cast<float>(btn_h)) / 2.f);
      g.end_rc = {btn_x, btn_y, btn_x + btn_w, btn_y + btn_h};

      const float text_x = mark.GetRight() + static_cast<float>(sx(12));
      const float text_w = static_cast<float>(btn_x) - text_x - static_cast<float>(sx(10));
      const float text_y = card.Y + static_cast<float>(sx(12));

      draw_string(gfx, L"К вам подключён сотрудник",
                  Gdiplus::RectF(text_x, text_y, text_w, static_cast<float>(sx(16))), label,
                  with_alpha(255, 75, 85, 99, global_a * content_a));
      const std::wstring who = g.admin.empty() ? L"Сотрудник" : g.admin;
      draw_string(gfx, who,
                  Gdiplus::RectF(text_x, text_y + static_cast<float>(sx(16)), text_w, static_cast<float>(sx(20))),
                  name_font, with_alpha(255, 17, 24, 39, global_a * content_a));
      draw_string(gfx, L"Защищённый сеанс Corax · можно завершить в любой момент",
                  Gdiplus::RectF(text_x, text_y + static_cast<float>(sx(36)), text_w, static_cast<float>(sx(14))),
                  secure, with_alpha(255, 100, 116, 139, global_a * content_a));

      Gdiplus::RectF box(static_cast<float>(g.end_rc.left), static_cast<float>(g.end_rc.top),
                         static_cast<float>(g.end_rc.right - g.end_rc.left),
                         static_cast<float>(g.end_rc.bottom - g.end_rc.top));
      fill_round(gfx, box, static_cast<float>(sx(8)), with_alpha(255, 254, 242, 242, global_a * content_a));
      Gdiplus::Pen btn_edge(with_alpha(255, 254, 202, 202, global_a * content_a), 1.f);
      Gdiplus::GraphicsPath btn_path;
      add_round(btn_path, box, static_cast<float>(sx(8)));
      gfx.DrawPath(&btn_edge, &btn_path);
      Gdiplus::SolidBrush ink(with_alpha(255, 185, 28, 28, global_a * content_a));
      gfx.DrawString(L"Завершить", -1, &btn, box, &center, &ink);
    } else {
      g.end_rc = {};
    }
  } else {
    g.card_rc = {};
    g.end_rc = {};
  }

  Gdiplus::BitmapData data;
  Gdiplus::Rect lock(0, 0, w, h);
  if (bmp.LockBits(&lock, Gdiplus::ImageLockModeRead, PixelFormat32bppPARGB, &data) != Gdiplus::Ok) return;
  BITMAPINFO info{};
  info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
  info.bmiHeader.biWidth = w;
  info.bmiHeader.biHeight = -h;
  info.bmiHeader.biPlanes = 1;
  info.bmiHeader.biBitCount = 32;
  info.bmiHeader.biCompression = BI_RGB;
  HDC screen = GetDC(nullptr);
  HDC mem = CreateCompatibleDC(screen);
  void* bits = nullptr;
  HBITMAP dib = CreateDIBSection(mem, &info, DIB_RGB_COLORS, &bits, nullptr, 0);
  if (dib && bits) {
    memcpy(bits, data.Scan0, static_cast<size_t>(w * h * 4));
    HGDIOBJ old = SelectObject(mem, dib);
    SIZE size{w, h};
    POINT src{0, 0};
    POINT dst{};
    RECT wr{};
    GetWindowRect(g.hwnd, &wr);
    dst.x = wr.left;
    dst.y = wr.top;
    const BYTE window_alpha = mul_alpha(255, global_a);
    BLENDFUNCTION blend{AC_SRC_OVER, 0, window_alpha, AC_SRC_ALPHA};
    UpdateLayeredWindow(g.hwnd, screen, &dst, &size, mem, &src, 0, &blend, ULW_ALPHA);
    SelectObject(mem, old);
  }
  if (dib) DeleteObject(dib);
  DeleteDC(mem);
  ReleaseDC(nullptr, screen);
  bmp.UnlockBits(&data);
}

bool hit(const RECT& rc, LPARAM lp) {
  if (rc.right <= rc.left || rc.bottom <= rc.top) return false;
  const int x = static_cast<short>(LOWORD(lp));
  const int y = static_cast<short>(HIWORD(lp));
  return x >= rc.left && x < rc.right && y >= rc.top && y < rc.bottom;
}

bool hit_screen(const RECT& rc, POINT screen_pt) {
  if (!g.hwnd || rc.right <= rc.left) return false;
  POINT pt = screen_pt;
  ScreenToClient(g.hwnd, &pt);
  return pt.x >= rc.left && pt.x < rc.right && pt.y >= rc.top && pt.y < rc.bottom;
}

void notify(int code) {
  if (g.tray) PostMessageW(g.tray, kAssistClick, static_cast<WPARAM>(code), 0);
}

void begin_outro() {
  if (!g.hwnd) return;
  if (g.phase == Phase::Outro) return;
  g.phase = Phase::Outro;
  g.phase_started = GetTickCount();
  g.progress = 0.f;
  g.closing = true;
  // Immediately leave the topmost band so the plaque does not freeze above apps.
  SetWindowPos(g.hwnd, HWND_NOTOPMOST, 0, 0, 0, 0,
               SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOSENDCHANGING | SWP_SHOWWINDOW);
  SetTimer(g.hwnd, kAnimTimer, kAnimMs, nullptr);
  present();
}

void on_anim_tick() {
  if (!g.hwnd) return;
  const DWORD now = GetTickCount();
  const DWORD elapsed = now - g.phase_started;

  if (g.phase == Phase::Intro) {
    constexpr DWORD kIntroMs = 720;
    g.progress = clampf(static_cast<float>(elapsed) / static_cast<float>(kIntroMs), 0.f, 1.f);
    present();
    if (g.progress >= 1.f) {
      g.phase = Phase::Live;
      g.phase_started = now;
      g.progress = 1.f;
      KillTimer(g.hwnd, kAnimTimer);
      place_window();
      present();
    }
    return;
  }

  if (g.phase == Phase::Live) return;

  constexpr DWORD kOutroMs = 420;
  g.progress = clampf(static_cast<float>(elapsed) / static_cast<float>(kOutroMs), 0.f, 1.f);
  present();
  if (g.progress >= 1.f) destroy_now();
}

LRESULT CALLBACK AssistWnd(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
  if (msg == WM_TIMER && wp == kAnimTimer) {
    on_anim_tick();
    return 0;
  }
  if (msg == WM_NCHITTEST) {
    POINT pt{static_cast<LONG>(static_cast<short>(LOWORD(lp))),
             static_cast<LONG>(static_cast<short>(HIWORD(lp)))};
    if (g.phase == Phase::Live && (hit_screen(g.end_rc, pt) || hit_screen(g.card_rc, pt))) {
      return HTCLIENT;
    }
    return HTTRANSPARENT;
  }
  if (msg == WM_MOUSEMOVE) {
    if (g.phase == Phase::Live) {
      SetCursor(LoadCursor(nullptr, hit(g.end_rc, lp) ? IDC_HAND : IDC_ARROW));
    }
    return 0;
  }
  if (msg == WM_LBUTTONUP) {
    if (g.phase == Phase::Live && hit(g.end_rc, lp) && !g.hangup_sent) {
      g.hangup_sent = true;
      notify(3);
    }
    return 0;
  }
  if (msg == WM_DESTROY) {
    KillTimer(hwnd, kAnimTimer);
    if (g.hwnd == hwnd) g.hwnd = nullptr;
    return 0;
  }
  return DefWindowProcW(hwnd, msg, wp, lp);
}

void ensure_class() {
  static bool once = false;
  if (once) return;
  once = true;
  WNDCLASSEXW wc{};
  wc.cbSize = sizeof(wc);
  wc.lpfnWndProc = AssistWnd;
  wc.hInstance = GetModuleHandleW(nullptr);
  wc.hCursor = LoadCursor(nullptr, IDC_ARROW);
  wc.lpszClassName = L"CORAXAssistBanner";
  RegisterClassExW(&wc);
}

void recreate() {
  ensure_gdiplus();
  ensure_class();
  g.scale = dpi_scale();
  g.width = sx(500);
  g.height = sx(168);
  g.phase = Phase::Intro;
  g.phase_started = GetTickCount();
  g.progress = 0.f;
  g.closing = false;
  g.hangup_sent = false;
  g.end_rc = {};
  g.card_rc = {};

  if (!g.hwnd) {
    const DWORD ex = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE;
    g.hwnd = CreateWindowExW(ex, L"CORAXAssistBanner", L"Corax Assist", WS_POPUP, 0, 0, g.width, g.height, nullptr,
                             nullptr, GetModuleHandleW(nullptr), nullptr);
    if (!g.hwnd) return;
  } else {
    KillTimer(g.hwnd, kAnimTimer);
    SetWindowPos(g.hwnd, HWND_TOPMOST, 0, 0, g.width, g.height,
                 SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOSENDCHANGING);
  }
  place_window();
  SetTimer(g.hwnd, kAnimTimer, kAnimMs, nullptr);
  present();
}

}  // namespace

void assist_ui_live(void* tray_hwnd, const std::string& admin_name) {
  g.tray = static_cast<HWND>(tray_hwnd);
  g.admin = util::widen(admin_name);
  if (g.hwnd && g.closing) destroy_now();
  recreate();
}

void assist_ui_hide() {
  if (!g.hwnd) return;
  if (g.phase == Phase::Outro || g.closing) {
    // Already collapsing — let the animation finish, but never stay topmost.
    SetWindowPos(g.hwnd, HWND_NOTOPMOST, 0, 0, 0, 0,
                 SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOSENDCHANGING);
    return;
  }
  // Session ended: collapse the plaque instead of freezing on top.
  begin_outro();
}

bool assist_ui_visible() { return g.hwnd != nullptr; }
