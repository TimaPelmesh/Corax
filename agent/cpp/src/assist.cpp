#include "assist.hpp"

#include "assist_ui.hpp"
#include "config.hpp"
#include "http.hpp"
#include "util.hpp"

#include <windows.h>
#include <wtsapi32.h>
#include <objidl.h>
#include <gdiplus.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#pragma comment(lib, "wtsapi32.lib")

#pragma comment(lib, "gdiplus.lib")

namespace {

constexpr UINT kStartMsg = WM_APP + 40;
constexpr UINT kClickMsg = WM_APP + 41;

struct State {
  HWND tray = nullptr;
  HANDLE waiter = nullptr;
  std::atomic<bool> stop{false};
  std::atomic<bool> live{false};
  std::atomic<int> monitor{0};
  // LAN defaults favour FPS; sharp mode raises these from the panel.
  std::atomic<int> quality{70};
  std::atomic<int> quality_request{70};
  std::mutex mu;
  std::string session_id;
  std::string admin;
};

struct MonitorRec {
  RECT rect{};
  bool primary = false;
};

struct FrameInfo {
  int mon = 0;
  int mc = 1;
  int sw = 0;
  int sh = 0;
  int dw = 0;
  int dh = 0;
  double cx = 0;
  double cy = 0;
  int cv = 0;
  int sd = 0;
  std::string screens;
};

State g;
std::mutex g_apply_mu;
std::mutex g_event_q_mu;
std::vector<std::string> g_event_q;
FrameInfo g_last_info;
HttpLane g_frame_lane;
HttpLane g_input_lane;
HttpLane g_pulse_lane;
ULONG_PTR g_gdiplus = 0;
bool g_gdiplus_ok = false;

std::string query_escape(const std::string& raw) {
  std::string out;
  for (unsigned char c : raw) {
    if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '_' ||
        c == '.') {
      out.push_back(static_cast<char>(c));
    } else {
      char buf[8];
      sprintf_s(buf, "%%%02X", c);
      out += buf;
    }
  }
  return out;
}

std::string json_str(const std::string& body, const std::string& key) {
  const std::string needle = "\"" + key + "\"";
  size_t pos = body.find(needle);
  if (pos == std::string::npos) return "";
  pos = body.find(':', pos + needle.size());
  if (pos == std::string::npos) return "";
  ++pos;
  while (pos < body.size() && (body[pos] == ' ' || body[pos] == '\t')) ++pos;
  if (pos >= body.size() || body[pos] != '"') return "";
  size_t end = body.find('"', pos + 1);
  if (end == std::string::npos) return "";
  return body.substr(pos + 1, end - pos - 1);
}

std::string json_text(const std::string& slice, const std::string& key) {
  const std::string needle = "\"" + key + "\"";
  size_t pos = slice.find(needle);
  if (pos == std::string::npos) return "";
  pos = slice.find(':', pos + needle.size());
  if (pos == std::string::npos) return "";
  pos = slice.find('"', pos + 1);
  if (pos == std::string::npos) return "";
  ++pos;
  std::string out;
  while (pos < slice.size()) {
    unsigned char c = static_cast<unsigned char>(slice[pos]);
    if (c == '"') break;
    if (c == '\\' && pos + 1 < slice.size()) {
      const char n = slice[++pos];
      if (n == 'n') out.push_back('\n');
      else if (n == 'r') out.push_back('\r');
      else if (n == 't') out.push_back('\t');
      else if (n == 'u' && pos + 4 < slice.size()) {
        int cp = 0;
        bool ok = true;
        for (int i = 0; i < 4; ++i) {
          const char h = slice[++pos];
          cp <<= 4;
          if (h >= '0' && h <= '9') cp += h - '0';
          else if (h >= 'a' && h <= 'f') cp += h - 'a' + 10;
          else if (h >= 'A' && h <= 'F') cp += h - 'A' + 10;
          else ok = false;
        }
        if (ok && cp > 0 && cp < 0x10000) {
          wchar_t wch = static_cast<wchar_t>(cp);
          char utf8[8] = {};
          const int n = WideCharToMultiByte(CP_UTF8, 0, &wch, 1, utf8, sizeof(utf8), nullptr, nullptr);
          if (n > 0) out.append(utf8, static_cast<size_t>(n));
        }
      } else {
        out.push_back(n);
      }
    } else {
      out.push_back(static_cast<char>(c));
    }
    ++pos;
    if (out.size() >= 4000) break;
  }
  return out;
}

size_t json_object_end(const std::string& body, size_t open) {
  bool in_str = false;
  bool esc = false;
  for (size_t i = open; i < body.size(); ++i) {
    const char c = body[i];
    if (in_str) {
      if (esc) esc = false;
      else if (c == '\\') esc = true;
      else if (c == '"') in_str = false;
      continue;
    }
    if (c == '"') in_str = true;
    else if (c == '}') return i;
  }
  return std::string::npos;
}

int json_int_near(const std::string& slice, const char* key, int fallback) {
  const std::string needle = std::string("\"") + key + "\"";
  size_t pos = slice.find(needle);
  if (pos == std::string::npos) return fallback;
  pos = slice.find(':', pos + needle.size());
  if (pos == std::string::npos) return fallback;
  ++pos;
  while (pos < slice.size() && (slice[pos] == ' ' || slice[pos] == '\t')) ++pos;
  try {
    return std::stoi(slice.substr(pos));
  } catch (...) {
    return fallback;
  }
}

double json_num_near(const std::string& slice, const char* key, double fallback) {
  const std::string needle = std::string("\"") + key + "\"";
  size_t pos = slice.find(needle);
  if (pos == std::string::npos) return fallback;
  pos = slice.find(':', pos + needle.size());
  if (pos == std::string::npos) return fallback;
  ++pos;
  while (pos < slice.size() && (slice[pos] == ' ' || slice[pos] == '\t')) ++pos;
  try {
    return std::stod(slice.substr(pos));
  } catch (...) {
    return fallback;
  }
}

void ensure_gdiplus() {
  if (g_gdiplus_ok) return;
  Gdiplus::GdiplusStartupInput input;
  if (Gdiplus::GdiplusStartup(&g_gdiplus, &input, nullptr) == Gdiplus::Ok) g_gdiplus_ok = true;
}

CLSID g_jpeg_clsid{};
bool g_jpeg_clsid_ok = false;

bool jpeg_clsid(CLSID* id) {
  if (g_jpeg_clsid_ok) {
    *id = g_jpeg_clsid;
    return true;
  }
  UINT num = 0, size = 0;
  Gdiplus::GetImageEncodersSize(&num, &size);
  if (!size) return false;
  std::vector<char> buf(size);
  auto* info = reinterpret_cast<Gdiplus::ImageCodecInfo*>(buf.data());
  Gdiplus::GetImageEncoders(num, size, info);
  for (UINT i = 0; i < num; ++i) {
    if (wcscmp(info[i].MimeType, L"image/jpeg") == 0) {
      g_jpeg_clsid = info[i].Clsid;
      g_jpeg_clsid_ok = true;
      *id = g_jpeg_clsid;
      return true;
    }
  }
  return false;
}

BOOL CALLBACK enum_monitors(HMONITOR monitor, HDC, LPRECT, LPARAM ctx) {
  auto* out = reinterpret_cast<std::vector<MonitorRec>*>(ctx);
  MONITORINFO info{};
  info.cbSize = sizeof(info);
  if (!GetMonitorInfoW(monitor, &info)) return TRUE;
  MonitorRec rec;
  rec.rect = info.rcMonitor;
  rec.primary = (info.dwFlags & MONITORINFOF_PRIMARY) != 0;
  out->push_back(rec);
  return TRUE;
}

std::vector<MonitorRec> list_monitors() {
  std::vector<MonitorRec> mons;
  EnumDisplayMonitors(nullptr, nullptr, enum_monitors, reinterpret_cast<LPARAM>(&mons));
  if (mons.empty()) {
    MonitorRec rec;
    rec.rect = {0, 0, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN)};
    rec.primary = true;
    mons.push_back(rec);
  }
  std::stable_partition(mons.begin(), mons.end(), [](const MonitorRec& item) { return item.primary; });
  return mons;
}

void fill_screens_meta(FrameInfo& info, const std::vector<MonitorRec>& mons, int index) {
  info.mon = index;
  info.mc = static_cast<int>(mons.size());
  info.screens.clear();
  for (size_t i = 0; i < mons.size(); ++i) {
    const int mw = mons[i].rect.right - mons[i].rect.left;
    const int mh = mons[i].rect.bottom - mons[i].rect.top;
    if (i) info.screens += ",";
    info.screens += std::to_string(mw) + "x" + std::to_string(mh);
    if (mons[i].primary) info.screens += "p";
  }
}

/** Lock screen only. A normal local or RDP desktop is "Default" and must stay controllable. */
bool is_locked_desktop() {
  HDESK input = OpenInputDesktop(0, FALSE, DESKTOP_READOBJECTS);
  if (!input) input = OpenInputDesktop(0, FALSE, MAXIMUM_ALLOWED);
  if (!input) return false;
  wchar_t name[256] = {};
  DWORD need = 0;
  const BOOL ok = GetUserObjectInformationW(input, UOI_NAME, name, sizeof(name), &need);
  CloseDesktop(input);
  if (!ok || !name[0]) return false;
  return _wcsicmp(name, L"Winlogon") == 0;
}

/** This tray serves Assist only while its logon session is the connected one (console or RDP). */
bool this_session_is_active() {
  DWORD sid = 0;
  if (!ProcessIdToSessionId(GetCurrentProcessId(), &sid) || sid == 0) return false;
  LPWSTR buf = nullptr;
  DWORD bytes = 0;
  if (!WTSQuerySessionInformationW(WTS_CURRENT_SERVER_HANDLE, sid, WTSConnectState, &buf, &bytes) || !buf) {
    return true;
  }
  const auto state = *reinterpret_cast<WTS_CONNECTSTATE_CLASS*>(buf);
  WTSFreeMemory(buf);
  return state == WTSActive;
}

bool encode_bitmap_jpeg(Gdiplus::Bitmap& image, int quality, std::string& out) {
  ensure_gdiplus();
  if (!g_gdiplus_ok) return false;
  CLSID jpeg{};
  if (!jpeg_clsid(&jpeg)) return false;
  IStream* stream = nullptr;
  if (CreateStreamOnHGlobal(nullptr, TRUE, &stream) != S_OK) return false;
  Gdiplus::EncoderParameters params;
  params.Count = 1;
  ULONG q = static_cast<ULONG>(std::max(45, std::min(92, quality)));
  params.Parameter[0].Guid = Gdiplus::EncoderQuality;
  params.Parameter[0].Type = Gdiplus::EncoderParameterValueTypeLong;
  params.Parameter[0].NumberOfValues = 1;
  params.Parameter[0].Value = &q;
  const bool saved = image.Save(stream, &jpeg, &params) == Gdiplus::Ok;
  if (!saved) {
    stream->Release();
    return false;
  }
  STATSTG stat{};
  stream->Stat(&stat, STATFLAG_NONAME);
  const ULONG len = static_cast<ULONG>(stat.cbSize.QuadPart);
  HGLOBAL hg = nullptr;
  GetHGlobalFromStream(stream, &hg);
  void* data = GlobalLock(hg);
  if (data && len) out.assign(static_cast<const char*>(data), len);
  if (data) GlobalUnlock(hg);
  stream->Release();
  return !out.empty();
}

bool encode_hbitmap_jpeg(HBITMAP bmp, int quality, std::string& out) {
  Gdiplus::Bitmap image(bmp, nullptr);
  return encode_bitmap_jpeg(image, quality, out);
}

bool grab_secure_placeholder(std::string& out, FrameInfo& info) {
  ensure_gdiplus();
  if (!g_gdiplus_ok) return false;
  const auto mons = list_monitors();
  int index = g.monitor.load();
  if (index < 0 || index >= static_cast<int>(mons.size())) index = 0;
  const RECT mon = mons[index].rect;
  const int sw = mon.right - mon.left;
  const int sh = mon.bottom - mon.top;
  const int dw = 960;
  const int dh = std::max(540, sh > 0 && sw > 0 ? sh * 960 / sw : 540);

  Gdiplus::Bitmap bmp(dw, dh, PixelFormat24bppRGB);
  Gdiplus::Graphics gfx(&bmp);
  gfx.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
  gfx.SetTextRenderingHint(Gdiplus::TextRenderingHintClearTypeGridFit);
  gfx.Clear(Gdiplus::Color(255, 18, 22, 30));

  Gdiplus::SolidBrush bar(Gdiplus::Color(255, 42, 48, 58));
  gfx.FillRectangle(&bar, 0, 0, dw, 4);

  Gdiplus::FontFamily family(L"Segoe UI");
  Gdiplus::Font title(&family, 26.f, Gdiplus::FontStyleBold, Gdiplus::UnitPixel);
  Gdiplus::Font body(&family, 16.f, Gdiplus::FontStyleRegular, Gdiplus::UnitPixel);
  Gdiplus::SolidBrush fg(Gdiplus::Color(255, 232, 236, 244));
  Gdiplus::SolidBrush muted(Gdiplus::Color(255, 152, 162, 178));
  Gdiplus::StringFormat center;
  center.SetAlignment(Gdiplus::StringAlignmentCenter);
  center.SetLineAlignment(Gdiplus::StringAlignmentCenter);

  const Gdiplus::RectF title_rc(40.f, static_cast<float>(dh) * 0.34f, static_cast<float>(dw) - 80.f, 40.f);
  const Gdiplus::RectF body_rc(60.f, static_cast<float>(dh) * 0.46f, static_cast<float>(dw) - 120.f, 72.f);
  gfx.DrawString(L"ПК заблокирован", -1, &title, title_rc, &center, &fg);
  gfx.DrawString(L"Управление недоступно, пока сеанс не разблокирован.\nВойдите — после этого откроется рабочий стол.",
                 -1, &body, body_rc, &center, &muted);

  HBITMAP hbmp = nullptr;
  if (bmp.GetHBITMAP(Gdiplus::Color(255, 18, 22, 30), &hbmp) != Gdiplus::Ok || !hbmp) return false;
  const bool ok = encode_hbitmap_jpeg(hbmp, 70, out);
  DeleteObject(hbmp);

  info.sw = sw;
  info.sh = sh;
  info.dw = dw;
  info.dh = dh;
  info.cx = 0.5;
  info.cy = 0.5;
  info.cv = 0;
  info.sd = 1;
  fill_screens_meta(info, mons, index);
  return ok;
}

void paint_cursor(HDC dc, const RECT& mon, int dw, int dh) {
  CURSORINFO info{};
  info.cbSize = sizeof(info);
  if (!GetCursorInfo(&info) || !(info.flags & CURSOR_SHOWING) || !info.hCursor) return;
  ICONINFO icon{};
  int hot_x = 0;
  int hot_y = 0;
  if (GetIconInfo(info.hCursor, &icon)) {
    hot_x = static_cast<int>(icon.xHotspot);
    hot_y = static_cast<int>(icon.yHotspot);
    if (icon.hbmMask) DeleteObject(icon.hbmMask);
    if (icon.hbmColor) DeleteObject(icon.hbmColor);
  }
  const int sw = mon.right - mon.left;
  const int sh = mon.bottom - mon.top;
  if (sw <= 0 || sh <= 0) return;
  const int x = (info.ptScreenPos.x - mon.left - hot_x) * dw / sw;
  const int y = (info.ptScreenPos.y - mon.top - hot_y) * dh / sh;
  DrawIconEx(dc, x, y, info.hCursor, 0, 0, 0, nullptr, DI_NORMAL | DI_DEFAULTSIZE);
}

struct CaptureBuf {
  HDC mem = nullptr;
  HBITMAP bmp = nullptr;
  HGDIOBJ old = nullptr;
  void* bits = nullptr;
  int dw = 0;
  int dh = 0;
  int stride = 0;

  void release() {
    if (mem && old) SelectObject(mem, old);
    old = nullptr;
    if (bmp) DeleteObject(bmp);
    bmp = nullptr;
    bits = nullptr;
    if (mem) DeleteDC(mem);
    mem = nullptr;
    dw = dh = stride = 0;
  }

  bool ensure(HDC screen, int width, int height) {
    if (mem && bmp && bits && dw == width && dh == height) return true;
    release();
    BITMAPINFO bmi{};
    bmi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    bmi.bmiHeader.biWidth = width;
    bmi.bmiHeader.biHeight = -height;  // top-down
    bmi.bmiHeader.biPlanes = 1;
    bmi.bmiHeader.biBitCount = 32;
    bmi.bmiHeader.biCompression = BI_RGB;
    mem = CreateCompatibleDC(screen);
    if (!mem) return false;
    bmp = CreateDIBSection(mem, &bmi, DIB_RGB_COLORS, &bits, nullptr, 0);
    if (!bmp || !bits) {
      release();
      return false;
    }
    old = SelectObject(mem, bmp);
    dw = width;
    dh = height;
    stride = width * 4;
    return true;
  }
};

CaptureBuf g_capture;
std::vector<MonitorRec> g_mons_cache;
DWORD g_mons_tick = 0;

const std::vector<MonitorRec>& cached_monitors() {
  const DWORD now = GetTickCount();
  if (g_mons_cache.empty() || now - g_mons_tick > 1500) {
    g_mons_cache = list_monitors();
    g_mons_tick = now;
  }
  return g_mons_cache;
}

bool grab_jpeg(std::string& out, FrameInfo& info, uint32_t* fingerprint) {
  ensure_gdiplus();
  if (!g_gdiplus_ok) return false;
  const auto& mons = cached_monitors();
  int index = g.monitor.load();
  if (index < 0 || index >= static_cast<int>(mons.size())) index = 0;
  const RECT mon = mons[index].rect;
  const int sw = mon.right - mon.left;
  const int sh = mon.bottom - mon.top;
  if (sw <= 0 || sh <= 0) return false;
  // Caps favour FPS on LAN. Sharp (≥84) keeps Full HD; smooth stays lighter.
  int cap = 1440;
  const int requested = g.quality_request.load();
  if (requested >= 84) cap = 1920;
  else if (requested <= 64) cap = 960;
  int dw = sw;
  int dh = sh;
  if (dw > cap) {
    dh = std::max(1, dh * cap / dw);
    dw = cap;
  }
  HDC screen = GetDC(nullptr);
  if (!screen) return false;
  if (!g_capture.ensure(screen, dw, dh)) {
    ReleaseDC(nullptr, screen);
    return false;
  }
  if (dw == sw && dh == sh) {
    BitBlt(g_capture.mem, 0, 0, dw, dh, screen, mon.left, mon.top, SRCCOPY | CAPTUREBLT);
  } else {
    SetStretchBltMode(g_capture.mem, COLORONCOLOR);
    SetBrushOrgEx(g_capture.mem, 0, 0, nullptr);
    StretchBlt(g_capture.mem, 0, 0, dw, dh, screen, mon.left, mon.top, sw, sh, SRCCOPY | CAPTUREBLT);
  }
  // Cursor is overlaid by the viewer — baking it into JPEG costs encode time.
  if (fingerprint) *fingerprint = 0;
  if (g_capture.old) {
    SelectObject(g_capture.mem, g_capture.old);
    g_capture.old = nullptr;
  }
  ReleaseDC(nullptr, screen);

  Gdiplus::Bitmap image(dw, dh, g_capture.stride, PixelFormat32bppRGB, static_cast<BYTE*>(g_capture.bits));
  const bool ok = encode_bitmap_jpeg(image, g.quality.load(), out);
  if (g_capture.mem && g_capture.bmp) g_capture.old = SelectObject(g_capture.mem, g_capture.bmp);
  if (!ok) return false;

  POINT cursor{};
  GetCursorPos(&cursor);
  info.sw = sw;
  info.sh = sh;
  info.dw = dw;
  info.dh = dh;
  info.cx = sw > 0 ? std::clamp((cursor.x - mon.left) / static_cast<double>(sw), 0.0, 1.0) : 0;
  info.cy = sh > 0 ? std::clamp((cursor.y - mon.top) / static_cast<double>(sh), 0.0, 1.0) : 0;
  CURSORINFO shown{};
  shown.cbSize = sizeof(shown);
  info.cv = (GetCursorInfo(&shown) && (shown.flags & CURSOR_SHOWING)) ? 1 : 0;
  info.sd = 0;
  fill_screens_meta(info, mons, index);
  return !out.empty();
}

void attach_input_desktop() {
  HDESK desk = OpenInputDesktop(0, FALSE, GENERIC_ALL);
  if (!desk) desk = OpenInputDesktop(0, FALSE, MAXIMUM_ALLOWED);
  if (!desk) return;
  SetThreadDesktop(desk);
  CloseDesktop(desk);
  MSG pump{};
  PeekMessageW(&pump, nullptr, 0, 0, PM_NOREMOVE);
}

void send_mouse_flags(DWORD flags, DWORD data = 0) {
  INPUT in{};
  in.type = INPUT_MOUSE;
  in.mi.dwFlags = flags;
  in.mi.mouseData = data;
  if (SendInput(1, &in, sizeof(INPUT)) == 0) {
    mouse_event(flags, 0, 0, data, 0);
  }
}

struct ClickAnchor {
  int x = 0;
  int y = 0;
  DWORD tick = 0;
  bool on = false;
};

ClickAnchor g_click;

bool near_last_click(int x, int y) {
  if (!g_click.on) return false;
  if (GetTickCount() - g_click.tick > GetDoubleClickTime()) return false;
  const int tolx = std::max(GetSystemMetrics(SM_CXDOUBLECLK) * 4, 28);
  const int toly = std::max(GetSystemMetrics(SM_CYDOUBLECLK) * 4, 28);
  return std::abs(x - g_click.x) <= tolx && std::abs(y - g_click.y) <= toly;
}

void absolute_move_input(INPUT& in, int sx, int sy) {
  const int virt_l = GetSystemMetrics(SM_XVIRTUALSCREEN);
  const int virt_t = GetSystemMetrics(SM_YVIRTUALSCREEN);
  const int virt_w = GetSystemMetrics(SM_CXVIRTUALSCREEN);
  const int virt_h = GetSystemMetrics(SM_CYVIRTUALSCREEN);
  in.type = INPUT_MOUSE;
  in.mi = {};
  in.mi.dx = virt_w > 1 ? static_cast<LONG>((sx - virt_l) * 65535.0 / (virt_w - 1)) : 0;
  in.mi.dy = virt_h > 1 ? static_cast<LONG>((sy - virt_t) * 65535.0 / (virt_h - 1)) : 0;
  in.mi.dwFlags = MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE | MOUSEEVENTF_VIRTUALDESK;
}

void apply_mouse(double nx, double ny, int button, int down) {
  attach_input_desktop();
  if (is_locked_desktop()) return;
  const auto& mons = cached_monitors();
  int index = g.monitor.load();
  if (index < 0 || index >= static_cast<int>(mons.size())) index = 0;
  const RECT mon = mons[index].rect;
  const int sw = mon.right - mon.left;
  const int sh = mon.bottom - mon.top;
  int sx = mon.left + static_cast<int>(std::lround(std::clamp(nx, 0.0, 1.0) * std::max(0, sw - 1)));
  int sy = mon.top + static_cast<int>(std::lround(std::clamp(ny, 0.0, 1.0) * std::max(0, sh - 1)));
  const bool click = down == 0 || down == 1;
  // A move between the two halves makes Windows throw the double-click away.
  const bool second_click = click && button == 0 && near_last_click(sx, sy);
  if (second_click) {
    sx = g_click.x;
    sy = g_click.y;
  }
  if (down == 1 && button == 0) {
    g_click.x = sx;
    g_click.y = sy;
    g_click.tick = GetTickCount();
    g_click.on = true;
  }
  HWND fg = GetForegroundWindow();
  DWORD fg_pid = 0;
  const DWORD fg_tid = fg ? GetWindowThreadProcessId(fg, &fg_pid) : 0;
  const DWORD my_tid = GetCurrentThreadId();
  const bool attached = fg_tid && fg_tid != my_tid && AttachThreadInput(my_tid, fg_tid, TRUE);

  if (second_click) {
    INPUT button_only{};
    button_only.type = INPUT_MOUSE;
    if (down == 1) button_only.mi.dwFlags = MOUSEEVENTF_LEFTDOWN;
    else button_only.mi.dwFlags = MOUSEEVENTF_LEFTUP;
    if (SendInput(1, &button_only, sizeof(INPUT)) == 0) {
      SetCursorPos(sx, sy);
      send_mouse_flags(button_only.mi.dwFlags);
    }
    if (attached) AttachThreadInput(my_tid, fg_tid, FALSE);
    return;
  }

  if (!click) {
    // Ignore jitter moves inside the double-click cell — they break dblclk.
    if (button == 0 && near_last_click(sx, sy)) {
      if (attached) AttachThreadInput(my_tid, fg_tid, FALSE);
      return;
    }
    INPUT move{};
    absolute_move_input(move, sx, sy);
    SendInput(1, &move, sizeof(INPUT));
    if (attached) AttachThreadInput(my_tid, fg_tid, FALSE);
    return;
  }

  // Atomic move+button so click/dblclk is not split by intervening pointer noise.
  INPUT batch[2] = {};
  absolute_move_input(batch[0], sx, sy);
  batch[1].type = INPUT_MOUSE;
  if (down == 1) {
    if (button == 0) batch[1].mi.dwFlags = MOUSEEVENTF_LEFTDOWN;
    else if (button == 2) batch[1].mi.dwFlags = MOUSEEVENTF_RIGHTDOWN;
    else if (button == 1) batch[1].mi.dwFlags = MOUSEEVENTF_MIDDLEDOWN;
  } else {
    if (button == 0) batch[1].mi.dwFlags = MOUSEEVENTF_LEFTUP;
    else if (button == 2) batch[1].mi.dwFlags = MOUSEEVENTF_RIGHTUP;
    else if (button == 1) batch[1].mi.dwFlags = MOUSEEVENTF_MIDDLEUP;
  }
  if (batch[1].mi.dwFlags) {
    if (SendInput(2, batch, sizeof(INPUT)) == 0) {
      SetCursorPos(sx, sy);
      send_mouse_flags(batch[1].mi.dwFlags);
    }
  }
  if (attached) AttachThreadInput(my_tid, fg_tid, FALSE);
}

int normalize_vk(int vk) {
  if (vk == 163) return 17;  // VK_RCONTROL → VK_CONTROL
  if (vk == 165) return 18;  // VK_RMENU → VK_MENU
  if (vk == 161) return 16;  // VK_RSHIFT → VK_SHIFT
  return vk;
}

bool fill_key(INPUT& in, int vk, int down) {
  vk = normalize_vk(vk);
  if (vk <= 0 || vk > 254) return false;
  in = {};
  in.type = INPUT_KEYBOARD;
  in.ki.wVk = static_cast<WORD>(vk);
  in.ki.wScan = static_cast<WORD>(MapVirtualKeyW(static_cast<UINT>(vk), MAPVK_VK_TO_VSC));
  DWORD flags = down ? 0 : KEYEVENTF_KEYUP;
  switch (vk) {
    case 33: case 34: case 35: case 36: case 37: case 38: case 39: case 40:
    case 44: case 45: case 46: case 91: case 92: case 93: case 111:
      flags |= KEYEVENTF_EXTENDEDKEY;
      break;
    default:
      break;
  }
  in.ki.dwFlags = flags;
  return true;
}

void apply_key(int vk, int down) {
  INPUT in{};
  if (!fill_key(in, vk, down)) return;
  attach_input_desktop();
  if (is_locked_desktop()) return;
  SendInput(1, &in, sizeof(INPUT));
}

void apply_text(const std::string& utf8) {
  if (utf8.empty()) return;
  attach_input_desktop();
  if (is_locked_desktop()) return;
  const std::wstring text = util::widen(utf8);
  size_t n = 0;
  for (wchar_t ch : text) {
    if (++n > 2000) break;
    if (ch == L'\r') continue;
    if (ch == L'\n') {
      apply_key(13, 1);
      apply_key(13, 0);
      continue;
    }
    if (ch == L'\t') {
      apply_key(9, 1);
      apply_key(9, 0);
      continue;
    }
    INPUT pair[2] = {};
    pair[0].type = INPUT_KEYBOARD;
    pair[0].ki.dwFlags = KEYEVENTF_UNICODE;
    pair[0].ki.wScan = ch;
    pair[1] = pair[0];
    pair[1].ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP;
    SendInput(2, pair, sizeof(INPUT));
  }
}

void apply_wheel(int delta) {
  attach_input_desktop();
  if (is_locked_desktop()) return;
  send_mouse_flags(MOUSEEVENTF_WHEEL, static_cast<DWORD>(delta));
}

void apply_events(const std::string& body) {
  std::lock_guard<std::mutex> lock(g_apply_mu);
  size_t events = body.find("\"events\"");
  if (events == std::string::npos) return;
  size_t i = body.find('[', events);
  if (i == std::string::npos) return;
  const size_t end = body.size();
  size_t cur = i;
  while (cur < end) {
    size_t obj = body.find('{', cur);
    if (obj == std::string::npos || obj >= end) break;
    size_t close = json_object_end(body, obj);
    if (close == std::string::npos || close > end) break;
    const std::string slice = body.substr(obj, close - obj + 1);
    const std::string t = json_str(slice, "t");
    if (t == "m") {
      apply_mouse(json_num_near(slice, "x", 0), json_num_near(slice, "y", 0), json_int_near(slice, "b", 0),
                  json_int_near(slice, "d", 2));
    } else if (t == "k") {
      // One SendInput for the whole chord. Split calls drop Ctrl before the letter arrives.
      INPUT batch[32];
      int n = 0;
      std::string current = slice;
      size_t current_close = close;
      for (;;) {
        if (n < 32 && fill_key(batch[n], json_int_near(current, "vk", 0), json_int_near(current, "d", 1))) ++n;
        size_t next_obj = body.find('{', current_close + 1);
        if (next_obj == std::string::npos || next_obj >= end) break;
        size_t next_close = json_object_end(body, next_obj);
        if (next_close == std::string::npos || next_close > end) break;
        std::string next = body.substr(next_obj, next_close - next_obj + 1);
        if (json_str(next, "t") != "k") break;
        current = std::move(next);
        current_close = next_close;
        close = next_close;
      }
      if (n) {
        attach_input_desktop();
        if (!is_locked_desktop()) SendInput(static_cast<UINT>(n), batch, sizeof(INPUT));
      }
    } else if (t == "w") {
      apply_wheel(json_int_near(slice, "d", 0));
    } else if (t == "x") {
      apply_text(json_text(slice, "text"));
    } else if (t == "s") {
      g.monitor.store(std::max(0, json_int_near(slice, "i", 0)));
    } else if (t == "q") {
      const int v = std::max(50, std::min(92, json_int_near(slice, "v", 70)));
      g.quality_request.store(v);
      g.quality.store(v);
    }
    cur = close + 1;
  }
}

void queue_events(const std::string& body) {
  if (body.find("\"events\"") == std::string::npos) return;
  std::lock_guard<std::mutex> lock(g_event_q_mu);
  if (g_event_q.size() > 64) g_event_q.erase(g_event_q.begin());
  g_event_q.push_back(body);
}

void drain_queued_events() {
  std::vector<std::string> batch;
  {
    std::lock_guard<std::mutex> lock(g_event_q_mu);
    batch.swap(g_event_q);
  }
  for (const std::string& body : batch) apply_events(body);
}

/** Tiny blit used only to notice that the picture changed, before a full JPEG encode. */
uint32_t dirty_hash(const RECT& mon) {
  const int dw = 64;
  const int dh = 36;
  const int sw = mon.right - mon.left;
  const int sh = mon.bottom - mon.top;
  if (sw <= 0 || sh <= 0) return 0;
  HDC screen = GetDC(nullptr);
  HDC mem = CreateCompatibleDC(screen);
  BITMAPINFO info{};
  info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
  info.bmiHeader.biWidth = dw;
  info.bmiHeader.biHeight = -dh;
  info.bmiHeader.biPlanes = 1;
  info.bmiHeader.biBitCount = 32;
  info.bmiHeader.biCompression = BI_RGB;
  void* bits = nullptr;
  HBITMAP dib = CreateDIBSection(mem, &info, DIB_RGB_COLORS, &bits, nullptr, 0);
  uint32_t hash = 0;
  if (dib && bits) {
    HGDIOBJ old = SelectObject(mem, dib);
    SetStretchBltMode(mem, COLORONCOLOR);
    StretchBlt(mem, 0, 0, dw, dh, screen, mon.left, mon.top, sw, sh, SRCCOPY);
    SelectObject(mem, old);
    const auto* px = static_cast<const uint32_t*>(bits);
    hash = 2166136261u;
    for (int i = 0; i < dw * dh; i += 2) {
      hash ^= px[i];
      hash *= 16777619u;
    }
  }
  if (dib) DeleteObject(dib);
  DeleteDC(mem);
  ReleaseDC(nullptr, screen);
  return hash;
}

struct FrameSlot {
  std::mutex mu;
  std::condition_variable cv;
  std::string jpeg;
  FrameInfo info;
  bool fresh = false;
  bool stop = false;
};

void publish_frame(FrameSlot& slot, std::string jpeg, const FrameInfo& info) {
  {
    std::lock_guard<std::mutex> lock(slot.mu);
    slot.jpeg = std::move(jpeg);
    slot.info = info;
    slot.fresh = true;
  }
  slot.cv.notify_one();
}

std::string frame_path(const std::string& sid, const std::string& host, const FrameInfo& info);

void sender_loop(FrameSlot& slot, const AgentConfig& cfg, const std::string& sid, const std::string& host) {
  while (!g.stop && g.live) {
    std::string jpeg;
    FrameInfo info;
    {
      std::unique_lock<std::mutex> lock(slot.mu);
      slot.cv.wait_for(lock, std::chrono::milliseconds(30), [&] { return slot.fresh || slot.stop || !g.live; });
      if (slot.stop || !g.live) break;
      if (!slot.fresh) continue;
      jpeg.swap(slot.jpeg);
      info = slot.info;
      slot.fresh = false;
    }
    if (jpeg.empty()) continue;
    HttpResult sent = http_lane(g_frame_lane, "POST", cfg.server_url, frame_path(sid, host, info), cfg.agent_token,
                                "image/jpeg", jpeg.data(), jpeg.size());
    if (sent.status == 410 || sent.status == 404) {
      g.live = false;
      break;
    }
    if (sent.ok) queue_events(sent.body);
  }
}

std::string frame_path(const std::string& sid, const std::string& host, const FrameInfo& info) {
  return "/api/v1/assist/sessions/" + sid + "/frame?hostname=" + query_escape(host) +
         "&mon=" + std::to_string(info.mon) + "&mc=" + std::to_string(info.mc) +
         "&cx=" + std::to_string(info.cx) + "&cy=" + std::to_string(info.cy) +
         "&cv=" + std::to_string(info.cv) + "&sd=" + std::to_string(info.sd) +
         "&w=" + std::to_string(info.dw) + "&h=" + std::to_string(info.dh) +
         "&mw=" + std::to_string(info.sw) + "&mh=" + std::to_string(info.sh) +
         "&screens=" + query_escape(info.screens);
}

void capture_loop() {
  AgentConfig cfg = load_agent_config();
  const std::string host = util::computer_hostname();
  std::string sid;
  {
    std::lock_guard<std::mutex> lock(g.mu);
    sid = g.session_id;
  }
  // live already set by start_capture()
  FrameSlot slot;
  std::thread sender([&] { sender_loop(slot, cfg, sid, host); });
  DWORD last_publish = 0;
  DWORD last_pulse = 0;
  LONG last_cursor_x = 0x7fffffff;
  LONG last_cursor_y = 0x7fffffff;
  bool last_secure = false;
  DWORD last_secure_sent = 0;

  while (!g.stop && g.live) {
    // One failed session check used to kill capture for good: the viewer kept
    // the last JPEG and the mouse went dead. Wait and try the same session again.
    if (!this_session_is_active()) {
      Sleep(200);
      continue;
    }
    // Move onto the unlocked desktop before any GDI work, so a lock → RDP login
    // can resume the real screen on this same thread.
    attach_input_desktop();
    const bool secure = is_locked_desktop();
    std::string jpeg;
    FrameInfo info;

    if (secure) {
      const DWORD now = GetTickCount();
      // Placeholder while the session is locked. Built off-thread so this
      // capture thread stays free to switch onto Default after unlock.
      if (!last_secure || now - last_secure_sent > 500) {
        jpeg.clear();
        std::thread([&] { grab_secure_placeholder(jpeg, info); }).join();
        if (!jpeg.empty()) {
          last_secure_sent = now;
          publish_frame(slot, std::move(jpeg), info);
        }
      }
      last_secure = true;
      Sleep(80);
      continue;
    }
    last_secure = false;

    const auto& mons = cached_monitors();
    int index = g.monitor.load();
    if (index < 0 || index >= static_cast<int>(mons.size())) index = 0;
    const DWORD now = GetTickCount();
    // 12 ms ≈ 80 fps. The old 125 ms gate is why the counter sat on 8.
    if (now - last_publish < 12) {
      POINT cursor{};
      GetCursorPos(&cursor);
      const bool cursor_moved = cursor.x != last_cursor_x || cursor.y != last_cursor_y;
      if (cursor_moved && g_last_info.dw > 0 && now - last_pulse >= 10) {
        last_cursor_x = cursor.x;
        last_cursor_y = cursor.y;
        last_pulse = now;
        FrameInfo pulse = g_last_info;
        const int sw = mons[index].rect.right - mons[index].rect.left;
        const int sh = mons[index].rect.bottom - mons[index].rect.top;
        pulse.cx = sw > 0 ? std::clamp((cursor.x - mons[index].rect.left) / static_cast<double>(sw), 0.0, 1.0) : 0;
        pulse.cy = sh > 0 ? std::clamp((cursor.y - mons[index].rect.top) / static_cast<double>(sh), 0.0, 1.0) : 0;
        pulse.cv = 1;
        pulse.sd = 0;
        pulse.mon = index;
        g_last_info.cx = pulse.cx;
        g_last_info.cy = pulse.cy;
        std::string sid_now;
        {
          std::lock_guard<std::mutex> lock(g.mu);
          sid_now = g.session_id;
        }
        if (!sid_now.empty()) {
          const std::string path = "/api/v1/assist/sessions/" + sid_now + "/pulse?hostname=" + query_escape(host) +
                                   "&mon=" + std::to_string(pulse.mon) + "&mc=" + std::to_string(pulse.mc) +
                                   "&cx=" + std::to_string(pulse.cx) + "&cy=" + std::to_string(pulse.cy) +
                                   "&cv=" + std::to_string(pulse.cv) + "&sd=0" +
                                   "&w=" + std::to_string(pulse.dw) + "&h=" + std::to_string(pulse.dh) +
                                   "&mw=" + std::to_string(pulse.sw) + "&mh=" + std::to_string(pulse.sh) +
                                   "&screens=" + query_escape(pulse.screens);
          HttpResult sent = http_lane(g_pulse_lane, "POST", cfg.server_url, path, cfg.agent_token, "application/json",
                                      "{}", 2);
          if (sent.status == 410 || sent.status == 404) {
            g.live = false;
            break;
          }
          if (sent.ok) queue_events(sent.body);
        }
      }
      Sleep(1);
      continue;
    }

    const DWORD encode_started = GetTickCount();
    if (!grab_jpeg(jpeg, info, nullptr)) {
      Sleep(8);
      continue;
    }
    const DWORD encode_ms = GetTickCount() - encode_started;
    // Keep the pipe light: shrink quality when encode or payload is heavy.
    if ((jpeg.size() > 160000 || encode_ms > 12) && g.quality.load() > 40) {
      g.quality.store(std::max(40, g.quality.load() - 6));
    } else if (jpeg.size() < 90000 && encode_ms < 8 && g.quality.load() < g.quality_request.load()) {
      g.quality.store(std::min(g.quality_request.load(), g.quality.load() + 2));
    }
    last_publish = GetTickCount();
    g_last_info = info;
    publish_frame(slot, std::move(jpeg), info);
  }
  {
    std::lock_guard<std::mutex> lock(slot.mu);
    slot.stop = true;
  }
  slot.cv.notify_all();
  if (sender.joinable()) sender.join();
  g_capture.release();
  http_lane_close(g_frame_lane);
  http_lane_close(g_pulse_lane);
  g.live = false;
  {
    std::lock_guard<std::mutex> lock(g.mu);
    g.session_id.clear();
  }
  if (g.tray) PostMessageW(g.tray, kClickMsg, 4, 0);
}

DWORD WINAPI capture_proc(LPVOID) {
  capture_loop();
  return 0;
}

void input_loop() {
  AgentConfig cfg = load_agent_config();
  const std::string host = util::computer_hostname();
  attach_input_desktop();
  while (!g.stop && g.live) {
    drain_queued_events();
    std::string sid;
    {
      std::lock_guard<std::mutex> lock(g.mu);
      sid = g.session_id;
    }
    if (sid.empty()) {
      Sleep(40);
      continue;
    }
    if (!this_session_is_active()) {
      Sleep(200);
      continue;
    }
    attach_input_desktop();
    if (is_locked_desktop()) {
      Sleep(80);
      continue;
    }
    const std::string path = "/api/v1/assist/sessions/" + sid + "/events?hostname=" + query_escape(host);
    HttpResult pulled = http_lane(g_input_lane, "GET", cfg.server_url, path, cfg.agent_token, "application/json",
                                  nullptr, 0);
    if (pulled.status == 410 || pulled.status == 404) break;
    if (pulled.ok) apply_events(pulled.body);
    // Capture publishes event bodies here. This thread is the only one that
    // injects them, so SetThreadDesktop still works after GDI starts.
    Sleep(2);
  }
  http_lane_close(g_input_lane);
}

DWORD WINAPI input_proc(LPVOID) {
  input_loop();
  return 0;
}

void start_capture() {
  bool expected = false;
  if (!g.live.compare_exchange_strong(expected, true)) return;
  HANDLE video = CreateThread(nullptr, 0, capture_proc, nullptr, 0, nullptr);
  if (video) CloseHandle(video);
  HANDLE input = CreateThread(nullptr, 0, input_proc, nullptr, 0, nullptr);
  if (input) CloseHandle(input);
}

void post_answer(bool accept) {
  AgentConfig cfg = load_agent_config();
  std::string sid;
  {
    std::lock_guard<std::mutex> lock(g.mu);
    sid = g.session_id;
  }
  if (sid.empty()) return;
  const std::string host = util::computer_hostname();
  const std::string body = std::string("{\"accept\":") + (accept ? "true" : "false") + ",\"hostname\":\"" + host +
                           "\"}";
  http_post_json(cfg.server_url, "/api/v1/assist/sessions/" + sid + "/answer", cfg.agent_token, body);
}

void post_hangup() {
  AgentConfig cfg = load_agent_config();
  std::string sid;
  {
    std::lock_guard<std::mutex> lock(g.mu);
    sid = g.session_id;
    g.session_id.clear();
  }
  if (sid.empty() || cfg.server_url.empty()) return;
  const std::string host = util::computer_hostname();
  // The tray window paints the banner. A blocking HTTP call here freezes that window.
  std::thread([cfg, sid, host] {
    http_post_json(cfg.server_url, "/api/v1/assist/sessions/" + sid + "/hangup?hostname=" + query_escape(host),
                   cfg.agent_token, "{}");
  }).detach();
}

DWORD WINAPI waiter_proc(LPVOID) {
  while (!g.stop) {
    AgentConfig cfg = load_agent_config();
    if (cfg.server_url.empty() || cfg.agent_token.empty() || !this_session_is_active()) {
      Sleep(800);
      continue;
    }
    const std::string host = util::computer_hostname();
    HttpResult r = http_get(cfg.server_url, "/api/v1/assist/pending?hostname=" + query_escape(host), cfg.agent_token);
    if (g.stop) break;
    if (!r.ok) {
      Sleep(600);
      continue;
    }
    const std::string id = json_str(r.body, "id");
    const std::string status = json_str(r.body, "status");
    // Silent: accepted; legacy agents may still see offered.
    if (id.empty() || (status != "accepted" && status != "offered" && status != "live")) continue;
    {
      std::lock_guard<std::mutex> lock(g.mu);
      g.session_id = id;
      g.admin = json_str(r.body, "admin_name");
    }
    if (status == "offered") post_answer(true);
    if (g.tray) PostMessageW(g.tray, kStartMsg, 0, 0);
    // Brief yield for the tray UI thread to show the banner and start capture.
    for (int i = 0; i < 25 && !g.stop && !g.live; ++i) Sleep(8);
    // Fallback if there is no tray HWND / message pump.
    if (!g.stop && !g.live) {
      std::string cur;
      {
        std::lock_guard<std::mutex> lock(g.mu);
        cur = g.session_id;
      }
      if (cur == id) start_capture();
    }
    while (!g.stop && g.live) Sleep(120);
  }
  return 0;
}

}  // namespace

void assist_tray_start(void* tray_hwnd) {
  g.tray = static_cast<HWND>(tray_hwnd);
  g.stop = false;
  g.waiter = CreateThread(nullptr, 0, waiter_proc, nullptr, 0, nullptr);
}

void assist_tray_stop() {
  g.stop = true;
  g.live = false;
  assist_ui_hide();
  if (g.waiter) {
    WaitForSingleObject(g.waiter, 1500);
    CloseHandle(g.waiter);
    g.waiter = nullptr;
  }
}

void assist_tray_handle(void* tray_hwnd, unsigned msg, unsigned long long wp) {
  g.tray = static_cast<HWND>(tray_hwnd);
  if (msg == kStartMsg) {
    std::string admin;
    {
      std::lock_guard<std::mutex> lock(g.mu);
      admin = g.admin;
    }
    assist_ui_live(tray_hwnd, admin);
    start_capture();
    return;
  }
  if (msg != kClickMsg) return;
  // 3 = employee hang-up; 4 = session ended on server (hide banner only).
  if (wp == 3) {
    g.live = false;
    post_hangup();
    assist_ui_hide();
  } else if (wp == 4) {
    assist_ui_hide();
  }
}
