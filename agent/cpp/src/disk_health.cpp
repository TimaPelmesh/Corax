#include "disk_health.hpp"
#include "util.hpp"

#include <windows.h>
#include <winioctl.h>

#include <cstdint>
#include <string>
#include <vector>

namespace {

constexpr DWORD kIoctlTimeoutMs = 400;
constexpr DWORD kBudgetMs = 6000;
constexpr int kHealthLogBytes = 512;

// Property ids from STORAGE_PROPERTY_ID. Numeric on purpose: the Win7-targeted
// headers this agent builds with do not list the Windows 10 values.
constexpr int kPropDevice = 0;
constexpr int kPropProtocol = 50;  // StorageDeviceProtocolSpecificProperty
constexpr int kPropTemperature = 52;

constexpr int kBusUsb = 7;
constexpr int kBusSd = 12;
constexpr int kBusMmc = 13;
constexpr int kBusVirtual = 14;
constexpr int kBusFileBacked = 15;
constexpr int kBusNvme = 17;

struct ProtocolData {
  DWORD protocol_type;
  DWORD data_type;
  DWORD request_value;
  DWORD request_sub;
  DWORD data_offset;
  DWORD data_length;
  DWORD fixed_return;
  DWORD reserved[3];
};
static_assert(sizeof(ProtocolData) == 40, "protocol header is 10 dwords");

struct ProtocolDescriptor {
  DWORD version;
  DWORD size;
  ProtocolData data;
};
static_assert(sizeof(ProtocolDescriptor) == 48, "protocol descriptor");

struct TempInfo {
  WORD index;
  SHORT temperature;
  SHORT over_threshold;
  SHORT under_threshold;
  BYTE over_changable;
  BYTE under_changable;
  BYTE event_generated;
  BYTE reserved0;
  DWORD reserved1;
};

struct TempDescriptor {
  DWORD version;
  DWORD size;
  SHORT critical_c;
  SHORT warning_c;
  WORD info_count;
  BYTE reserved0[2];
  DWORD reserved1[2];
  TempInfo info[4];
};

struct SmartAttr {
  int id = 0;
  int current = 0;
  uint64_t raw = 0;
};

ULONGLONG g_spent_ms = 0;

bool budget_left() { return g_spent_ms < kBudgetMs; }

void spend(ULONGLONG ms) {
  if (ms > kBudgetMs) ms = kBudgetMs;
  g_spent_ms += ms;
}

bool ioctl_timed(HANDLE handle, DWORD code, void* in_buf, DWORD in_len, void* out_buf, DWORD out_len, DWORD& returned) {
  if (!budget_left()) return false;
  OVERLAPPED ov{};
  ov.hEvent = CreateEventW(nullptr, TRUE, FALSE, nullptr);
  if (!ov.hEvent) return false;
  const ULONGLONG started = GetTickCount64();
  returned = 0;
  BOOL ok = DeviceIoControl(handle, code, in_buf, in_len, out_buf, out_len, &returned, &ov);
  if (!ok && GetLastError() == ERROR_IO_PENDING) {
    const DWORD wait = WaitForSingleObject(ov.hEvent, kIoctlTimeoutMs);
    if (wait != WAIT_OBJECT_0) {
      CancelIoEx(handle, &ov);
      WaitForSingleObject(ov.hEvent, 200);
      CloseHandle(ov.hEvent);
      spend(GetTickCount64() - started);
      return false;
    }
    ok = GetOverlappedResult(handle, &ov, &returned, FALSE);
  }
  CloseHandle(ov.hEvent);
  spend(GetTickCount64() - started);
  return ok == TRUE && returned > 0;
}

std::string descriptor_string(const BYTE* base, DWORD size, DWORD offset) {
  if (offset == 0 || offset >= size) return {};
  std::string out;
  for (DWORD i = offset; i < size; ++i) {
    unsigned char c = base[i];
    if (c == 0) break;
    if (c < 32 || c > 126) continue;
    out.push_back(static_cast<char>(c));
  }
  return util::trim(out);
}

int clamp_band(int value, int lo, int hi, bool& ok) {
  if (value < lo || value > hi) {
    ok = false;
    return 0;
  }
  ok = true;
  return value;
}

uint64_t read_le(const BYTE* p, int n) {
  uint64_t v = 0;
  for (int i = 0; i < n; ++i) v |= static_cast<uint64_t>(p[i]) << (8 * i);
  return v;
}

bool parse_smart(const BYTE* vendor, std::vector<SmartAttr>& out) {
  int known = 0;
  for (int i = 0; i < 30; ++i) {
    const BYTE* a = vendor + 2 + i * 12;
    const int id = a[0];
    if (id == 0) continue;
    SmartAttr row;
    row.id = id;
    row.current = a[3];
    row.raw = read_le(a + 5, 6);
    out.push_back(row);
    if (id == 1 || id == 3 || id == 5 || id == 9 || id == 12 || id == 194 || id == 197) ++known;
  }
  return known >= 2;
}

const SmartAttr* find_attr(const std::vector<SmartAttr>& rows, int id) {
  for (const auto& row : rows) {
    if (row.id == id) return &row;
  }
  return nullptr;
}

void note_temp(DiskSummary& d, int celsius) {
  bool ok = false;
  const int v = clamp_band(celsius, 1, 99, ok);
  if (!ok) return;
  d.temperature_c = v;
  d.temp_ok = true;
}

void note_hours(DiskSummary& d, uint64_t hours) {
  if (hours < 1 || hours > 150000) return;
  d.power_on_hours = static_cast<int>(hours);
  d.hours_ok = true;
}

void note_cycles(DiskSummary& d, uint64_t cycles) {
  if (cycles > 1000000) return;
  d.power_cycles = static_cast<int>(cycles);
  d.cycles_ok = true;
}

void apply_smart(DiskSummary& d, const BYTE* vendor, bool predict_failure) {
  std::vector<SmartAttr> rows;
  if (!parse_smart(vendor, rows)) {
    if (predict_failure) d.health = "bad";
    return;
  }
  if (const auto* temp = find_attr(rows, 194)) {
    int c = static_cast<int>(temp->raw & 0xff);
    if (c < 1 || c > 99) c = temp->current;
    note_temp(d, c);
  }
  if (!d.temp_ok) {
    if (const auto* temp = find_attr(rows, 190)) {
      int c = static_cast<int>(temp->raw & 0xff);
      if (c < 1 || c > 99) c = temp->current;
      note_temp(d, c);
    }
  }
  if (const auto* hours = find_attr(rows, 9)) note_hours(d, hours->raw);
  if (const auto* cycles = find_attr(rows, 12)) note_cycles(d, cycles->raw);
  if (const auto* realloc = find_attr(rows, 5)) {
    if (realloc->raw <= 1000000) {
      d.reallocated = static_cast<int>(realloc->raw);
      d.realloc_ok = true;
    }
  }
  uint64_t pending = 0;
  bool have_pending = false;
  if (const auto* row = find_attr(rows, 197)) {
    pending = row->raw;
    have_pending = true;
  }
  if (const auto* row = find_attr(rows, 198)) {
    if (!have_pending || row->raw > pending) pending = row->raw;
    have_pending = true;
  }
  if (have_pending && pending <= 1000000) {
    d.pending = static_cast<int>(pending);
    d.pending_ok = true;
  }
  int life = -1;
  const int life_ids[] = {202, 233, 177, 173, 167, 168, 231};
  for (int id : life_ids) {
    if (id == 231 && !d.temp_ok) continue;
    const auto* row = find_attr(rows, id);
    if (!row || row->current < 1 || row->current > 100) continue;
    if (life < 0 || row->current < life) life = row->current;
  }
  if (life >= 0) {
    d.health_percent = life;
    d.health_percent_ok = true;
    d.wear_percent = 100 - life;
    d.wear_ok = true;
  }
  if (predict_failure) d.health = "bad";
}

void apply_nvme_log(DiskSummary& d, const BYTE* log) {
  const int warning = log[0];
  const int kelvin = log[1] | (log[2] << 8);
  const int spare = log[3];
  const int used = log[5];
  if (warning == 0 && kelvin == 0 && spare == 0 && used == 0) return;
  if (kelvin >= 200 && kelvin <= 400) note_temp(d, kelvin - 273);
  const int spare_threshold = log[4];
  if (spare <= 100) {
    d.available_spare = spare;
    d.spare_ok = true;
  }
  if (used <= 100) {
    d.wear_percent = used;
    d.wear_ok = true;
    d.health_percent = 100 - used;
    d.health_percent_ok = true;
  }
  note_cycles(d, read_le(log + 112, 8));
  note_hours(d, read_le(log + 128, 8));
  const uint64_t media_errors = read_le(log + 160, 8);
  if (media_errors > 0 && media_errors <= 1000000 && !d.pending_ok) {
    d.pending = static_cast<int>(media_errors);
    d.pending_ok = true;
  }
  // Bit 1 is temperature. The other warning bits are spare, reliability, read-only, backup.
  if (warning & 0x1D) d.health = "bad";
  else if ((warning & 0x02) && d.health != "bad") d.health = "caution";
  if (d.spare_ok && spare_threshold <= 100 && spare < spare_threshold) d.health = "bad";
}

void finalize_health(DiskSummary& d) {
  if (d.health == "bad") return;
  const bool worn_out = (d.wear_ok && d.wear_percent >= 95) || (d.health_percent_ok && d.health_percent <= 5);
  const bool caution = (d.wear_ok && d.wear_percent >= 80) || (d.health_percent_ok && d.health_percent <= 20) ||
                       (d.realloc_ok && d.reallocated > 0) || (d.pending_ok && d.pending > 0) ||
                       (d.temp_ok && d.temperature_c >= 60);
  const bool any = d.temp_ok || d.wear_ok || d.health_percent_ok || d.hours_ok || d.spare_ok || d.realloc_ok;
  if (worn_out) d.health = "bad";
  else if (d.health == "caution" || caution) d.health = "caution";
  else if (any) d.health = "good";
  else d.health = "unknown";
}

bool query_identity(HANDLE handle, DiskSummary& d) {
  STORAGE_PROPERTY_QUERY query{};
  query.PropertyId = static_cast<STORAGE_PROPERTY_ID>(kPropDevice);
  query.QueryType = PropertyStandardQuery;
  BYTE out[1024]{};
  DWORD got = 0;
  if (!ioctl_timed(handle, IOCTL_STORAGE_QUERY_PROPERTY, &query, sizeof(query), out, sizeof(out), got)) return false;
  if (got < 36) return false;
  const DWORD size = *reinterpret_cast<DWORD*>(out + 4);
  const DWORD usable = size > 0 && size < got ? size : got;
  const bool removable = out[10] != 0;
  const int bus = static_cast<int>(*reinterpret_cast<DWORD*>(out + 28));
  if (bus == kBusUsb || bus == kBusSd || bus == kBusMmc || bus == kBusVirtual || bus == kBusFileBacked) return false;
  if (removable && bus != kBusNvme) return false;
  d.serial = descriptor_string(out, usable, *reinterpret_cast<DWORD*>(out + 24));
  d.model = descriptor_string(out, usable, *reinterpret_cast<DWORD*>(out + 16));
  if (bus == kBusNvme) d.bus = "NVMe";
  else if (bus == 11) d.bus = "SATA";
  else if (bus == 10) d.bus = "SAS";
  else if (bus == 8) d.bus = "RAID";
  else d.bus = "other";
  d.opened = true;
  return true;
}

void query_temperature(HANDLE handle, DiskSummary& d) {
  STORAGE_PROPERTY_QUERY query{};
  query.PropertyId = static_cast<STORAGE_PROPERTY_ID>(kPropTemperature);
  query.QueryType = PropertyStandardQuery;
  TempDescriptor out{};
  DWORD got = 0;
  if (!ioctl_timed(handle, IOCTL_STORAGE_QUERY_PROPERTY, &query, sizeof(query), &out, sizeof(out), got)) return;
  if (got < 24 || out.info_count == 0) return;
  const int fit = static_cast<int>((got - 24) / sizeof(TempInfo));
  int count = out.info_count > 4 ? 4 : static_cast<int>(out.info_count);
  if (count > fit) count = fit;
  if (count <= 0) return;
  int best = -1;
  for (int i = 0; i < count; ++i) {
    const WORD raw = static_cast<WORD>(out.info[i].temperature);
    if (raw == 0x8000) continue;
    const int c = out.info[i].temperature;
    if (c >= 1 && c <= 99 && c > best) best = c;
  }
  if (best > 0) note_temp(d, best);
}

void query_predict(HANDLE handle, DiskSummary& d) {
  STORAGE_PREDICT_FAILURE out{};
  DWORD got = 0;
  if (!ioctl_timed(handle, IOCTL_STORAGE_PREDICT_FAILURE, nullptr, 0, &out, sizeof(out), got)) return;
  if (got < sizeof(DWORD)) return;
  apply_smart(d, out.VendorSpecific, out.PredictFailure != 0);
}

void query_nvme_health(HANDLE handle, DiskSummary& d) {
  if (d.bus != "NVMe") return;
  constexpr DWORD kHeader = 8;
  constexpr DWORD kPacket = kHeader + sizeof(ProtocolData) + kHealthLogBytes;
  std::vector<BYTE> buf(kPacket, 0);
  auto* query = reinterpret_cast<STORAGE_PROPERTY_QUERY*>(buf.data());
  query->PropertyId = static_cast<STORAGE_PROPERTY_ID>(kPropProtocol);
  query->QueryType = PropertyStandardQuery;
  auto* proto = reinterpret_cast<ProtocolData*>(buf.data() + kHeader);
  proto->protocol_type = 3;  // ProtocolTypeNvme
  proto->data_type = 2;      // NVMeDataTypeLogPage
  proto->request_value = 0x02;
  proto->data_offset = sizeof(ProtocolData);
  proto->data_length = kHealthLogBytes;
  DWORD got = 0;
  if (!ioctl_timed(handle, IOCTL_STORAGE_QUERY_PROPERTY, buf.data(), static_cast<DWORD>(buf.size()), buf.data(),
                   static_cast<DWORD>(buf.size()), got)) {
    return;
  }
  if (got < sizeof(ProtocolDescriptor)) return;
  const auto* desc = reinterpret_cast<const ProtocolDescriptor*>(buf.data());
  if (desc->version < sizeof(ProtocolDescriptor) || desc->size < sizeof(ProtocolDescriptor)) return;
  const DWORD offset = desc->data.data_offset;
  const DWORD length = desc->data.data_length;
  if (offset < sizeof(ProtocolData) || length < 176) return;
  const DWORD start = kHeader + offset;
  if (start + 176 > buf.size()) return;
  apply_nvme_log(d, buf.data() + start);
}

HANDLE open_drive(int index) {
  wchar_t path[40];
  swprintf_s(path, L"\\\\.\\PhysicalDrive%d", index);
  const DWORD share = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
  HANDLE handle = CreateFileW(path, 0, share, nullptr, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, nullptr);
  if (handle != INVALID_HANDLE_VALUE) return handle;
  return CreateFileW(path, GENERIC_READ, share, nullptr, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, nullptr);
}

}  // namespace

void reset_disk_summary_budget() { g_spent_ms = 0; }

DiskSummary read_disk_summary(int index) {
  DiskSummary row;
  row.index = index;
  if (index < 0 || index > 32 || !budget_left()) return row;
  HANDLE handle = open_drive(index);
  if (handle == INVALID_HANDLE_VALUE) return row;
  if (!query_identity(handle, row)) {
    CloseHandle(handle);
    return row;
  }
  query_temperature(handle, row);
  query_predict(handle, row);
  query_nvme_health(handle, row);
  CloseHandle(handle);
  finalize_health(row);
  return row;
}

bool disk_summary_verdict(const DiskSummary& row) {
  return row.health == "good" || row.health == "caution" || row.health == "bad";
}

void write_disk_summary(JsonWriter& j, const DiskSummary& row) {
  if (row.temp_ok) {
    j.key("temperature_c");
    j.value(static_cast<int64_t>(row.temperature_c));
  }
  if (row.wear_ok) {
    j.key("wear_percent");
    j.value(static_cast<int64_t>(row.wear_percent));
  }
  if (row.health_percent_ok) {
    j.key("health_percent");
    j.value(static_cast<int64_t>(row.health_percent));
  }
  if (row.hours_ok) {
    j.key("power_on_hours");
    j.value(static_cast<int64_t>(row.power_on_hours));
  }
  if (row.cycles_ok) {
    j.key("power_cycle_count");
    j.value(static_cast<int64_t>(row.power_cycles));
  }
  if (row.realloc_ok) {
    j.key("reallocated_sectors");
    j.value(static_cast<int64_t>(row.reallocated));
  }
  if (row.pending_ok) {
    j.key("pending_sectors");
    j.value(static_cast<int64_t>(row.pending));
  }
  if (row.spare_ok) {
    j.key("available_spare");
    j.value(static_cast<int64_t>(row.available_spare));
  }
}
