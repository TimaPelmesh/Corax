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
  const int y = work.top + sx(10);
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
  gfx.SetTextRenderingHint(Gdiplus::TextRenderingHintClearTypeGridFit);
  gfx.Clear(Gdiplus::Color(0, 0, 0, 0));

  const float margin = static_cast<float>(sx(10));
  const float card_h = static_cast<float>(sx(56));
  const float card_w = static_cast<float>(w) - margin * 2.f;
  const float card_x = margin;
  const float card_y = margin;

  float slide = 1.f;
  float alpha = 1.f;
  if (g.phase == Phase::Intro) {
    slide = ease_out_cubic(g.progress);
    alpha = ease_out_cubic(clampf(g.progress / 0.55f, 0.f, 1.f));
  } else if (g.phase == Phase::Outro) {
    slide = 1.f - ease_in_cubic(g.progress);
    alpha = 1.f - ease_in_cubic(clampf(g.progress / 0.85f, 0.f, 1.f));
  }

  const float y = card_y - (1.f - slide) * static_cast<float>(sx(18));
  Gdiplus::RectF card(card_x, y, card_w, card_h);
  g.card_rc = {static_cast<LONG>(card.X), static_cast<LONG>(card.Y), static_cast<LONG>(card.GetRight()),
               static_cast<LONG>(card.GetBottom())};
  const float radius = static_cast<float>(sx(12));

  // Soft shadow (neutral, no blue glow).
  fill_round(gfx, Gdiplus::RectF(card.X, card.Y + static_cast<float>(sx(3)), card.Width, card.Height), radius,
             with_alpha(36, 0, 0, 0, alpha));

  Gdiplus::GraphicsPath clip;
  add_round(clip, card, radius);
  // Corax-like dark surface — readable on light and dark desktops.
  Gdiplus::SolidBrush surface(with_alpha(246, 12, 16, 24, alpha));
  gfx.FillPath(&surface, &clip);
  Gdiplus::Pen edge(with_alpha(255, 38, 48, 62, alpha), 1.f);
  gfx.DrawPath(&edge, &clip);

  Gdiplus::FontFamily family(L"Segoe UI");
  Gdiplus::Font label(&family, static_cast<float>(sx(11)), Gdiplus::FontStyleRegular, Gdiplus::UnitPixel);
  Gdiplus::Font name_font(&family, static_cast<float>(sx(14)), Gdiplus::FontStyleBold, Gdiplus::UnitPixel);
  Gdiplus::Font btn(&family, static_cast<float>(sx(12)), Gdiplus::FontStyleBold, Gdiplus::UnitPixel);
  Gdiplus::StringFormat center;
  center.SetAlignment(Gdiplus::StringAlignmentCenter);
  center.SetLineAlignment(Gdiplus::StringAlignmentCenter);

  const int btn_w = sx(104);
  const int btn_h = sx(30);
  const int btn_x = static_cast<int>(card.GetRight()) - sx(12) - btn_w;
  const int btn_y = static_cast<int>(card.Y + (card.Height - static_cast<float>(btn_h)) / 2.f);
  if (g.phase != Phase::Outro && alpha > 0.6f) {
    g.end_rc = {btn_x, btn_y, btn_x + btn_w, btn_y + btn_h};
  } else {
    g.end_rc = {};
  }

  const float text_x = card.X + static_cast<float>(sx(16));
  const float text_w = static_cast<float>(btn_x) - text_x - static_cast<float>(sx(12));
  const float text_y = card.Y + static_cast<float>(sx(10));
  const std::wstring who = g.admin.empty() ? L"Сотрудник поддержки" : g.admin;

  draw_string(gfx, L"Удалённый сеанс",
              Gdiplus::RectF(text_x, text_y, text_w, static_cast<float>(sx(15))), label,
              with_alpha(255, 156, 168, 186, alpha));
  draw_string(gfx, who.empty() ? L"Подключился сотрудник" : (L"Подключился · " + who),
              Gdiplus::RectF(text_x, text_y + static_cast<float>(sx(16)), text_w, static_cast<float>(sx(20))),
              name_font, with_alpha(255, 236, 240, 248, alpha));

  Gdiplus::RectF box(static_cast<float>(btn_x), static_cast<float>(btn_y), static_cast<float>(btn_w),
                     static_cast<float>(btn_h));
  fill_round(gfx, box, static_cast<float>(sx(8)), with_alpha(255, 28, 18, 22, alpha));
  Gdiplus::Pen btn_edge(with_alpha(255, 120, 52, 52, alpha), 1.f);
  Gdiplus::GraphicsPath btn_path;
  add_round(btn_path, box, static_cast<float>(sx(8)));
  gfx.DrawPath(&btn_edge, &btn_path);
  Gdiplus::SolidBrush ink(with_alpha(255, 252, 198, 198, alpha));
  gfx.DrawString(L"Завершить", -1, &btn, box, &center, &ink);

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
  if (dib && bits && data.Stride >= w * 4) {
    for (int row = 0; row < h; ++row) {
      memcpy(static_cast<BYTE*>(bits) + static_cast<size_t>(row) * w * 4,
             static_cast<BYTE*>(data.Scan0) + static_cast<size_t>(row) * data.Stride,
             static_cast<size_t>(w * 4));
    }
    HGDIOBJ old = SelectObject(mem, dib);
    SIZE size{w, h};
    POINT src{0, 0};
    POINT dst{};
    RECT wr{};
    GetWindowRect(g.hwnd, &wr);
    dst.x = wr.left;
    dst.y = wr.top;
    BLENDFUNCTION blend{AC_SRC_OVER, 0, 255, AC_SRC_ALPHA};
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
  g.end_rc = {};
  SetTimer(g.hwnd, kAnimTimer, kAnimMs, nullptr);
  present();
}

void on_anim_tick() {
  if (!g.hwnd) return;
  const DWORD now = GetTickCount();
  const DWORD elapsed = now - g.phase_started;

  if (g.phase == Phase::Intro) {
    constexpr DWORD kIntroMs = 320;
    g.progress = clampf(static_cast<float>(elapsed) / static_cast<float>(kIntroMs), 0.f, 1.f);
    present();
    if (g.progress >= 1.f) {
      g.phase = Phase::Live;
      g.phase_started = now;
      g.progress = 1.f;
      KillTimer(g.hwnd, kAnimTimer);
      present();
    }
    return;
  }

  if (g.phase == Phase::Live) return;

  constexpr DWORD kOutroMs = 260;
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
    if (g.phase != Phase::Outro && hit_screen(g.end_rc, pt)) return HTCLIENT;
    if (g.phase == Phase::Live && hit_screen(g.card_rc, pt)) return HTCLIENT;
    return HTTRANSPARENT;
  }
  if (msg == WM_MOUSEMOVE) {
    if (g.phase != Phase::Outro) {
      SetCursor(LoadCursor(nullptr, hit(g.end_rc, lp) ? IDC_HAND : IDC_ARROW));
    }
    return 0;
  }
  if (msg == WM_LBUTTONUP) {
    if (g.phase != Phase::Outro && hit(g.end_rc, lp) && !g.hangup_sent) {
      g.hangup_sent = true;
      begin_outro();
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
  g.width = sx(420);
  g.height = sx(76);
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
  if (g.phase == Phase::Outro || g.closing) return;
  begin_outro();
}

bool assist_ui_visible() { return g.hwnd != nullptr; }
