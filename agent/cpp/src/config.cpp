#include "config.hpp"
#include "secure_config.hpp"
#include "util.hpp"
#include <cstring>
#include <regex>

// Static image: BEGIN + ~7.6KB pad + END — panel injects JSON between markers.
extern "C" char CORAX_CONFIG_SLOT[kConfigSlotBytes] =
    "<<<CORAX_CFG_BEGIN>>>"
    "{}"
#include "config_slot_seed.inc"
    "<<<CORAX_CFG_END>>>";

namespace {

const char* find_bytes(const char* hay, size_t hay_n, const char* needle) {
  size_t n = std::strlen(needle);
  if (n == 0 || n > hay_n) return nullptr;
  for (size_t i = 0; i + n <= hay_n; ++i) {
    if (std::memcmp(hay + i, needle, n) == 0) return hay + i;
  }
  return nullptr;
}

bool json_bool(const std::string& json, const std::string& key, bool def) {
  std::regex re("\"" + key + "\"\\s*:\\s*(true|false)", std::regex::icase);
  std::smatch m;
  if (!std::regex_search(json, m, re)) return def;
  return util::to_lower(m[1].str()) == "true";
}

std::string json_string(const std::string& json, const std::string& key) {
  std::regex re("\"" + key + "\"\\s*:\\s*\"([^\"]*)\"");
  std::smatch m;
  if (!std::regex_search(json, m, re)) return {};
  return m[1].str();
}

int json_int(const std::string& json, const std::string& key, int def) {
  std::regex re("\"" + key + "\"\\s*:\\s*(-?[0-9]+)");
  std::smatch m;
  if (!std::regex_search(json, m, re)) return def;
  try {
    return std::stoi(m[1].str());
  } catch (...) {
    return def;
  }
}

std::string extract_object(const std::string& json, const std::string& key) {
  std::string needle = "\"" + key + "\"";
  size_t p = json.find(needle);
  if (p == std::string::npos) return {};
  p = json.find('{', p);
  if (p == std::string::npos) return {};
  int depth = 0;
  for (size_t i = p; i < json.size(); ++i) {
    if (json[i] == '{') ++depth;
    else if (json[i] == '}') {
      --depth;
      if (depth == 0) return json.substr(p, i - p + 1);
    }
  }
  return {};
}

void apply_modules(AgentModules& m, const std::string& mods) {
  if (mods.empty()) return;
  m.patches = json_bool(mods, "patches", m.patches);
  m.network = json_bool(mods, "network", m.network);
  m.domain_sessions = json_bool(mods, "domain_sessions", m.domain_sessions);
  m.bitlocker = json_bool(mods, "bitlocker", m.bitlocker);
  m.tpm_secureboot = json_bool(mods, "tpm_secureboot", m.tpm_secureboot);
  m.antivirus = json_bool(mods, "antivirus", m.antivirus);
  m.startup = json_bool(mods, "startup", m.startup);
  m.services = json_bool(mods, "services", m.services);
  m.storage_health = json_bool(mods, "storage_health", m.storage_health);
  m.battery = json_bool(mods, "battery", m.battery);
  m.windows_features = json_bool(mods, "windows_features", m.windows_features);
  m.office = json_bool(mods, "office", m.office);
  m.usb_history = json_bool(mods, "usb_history", m.usb_history);
  m.docker_wsl = json_bool(mods, "docker_wsl", m.docker_wsl);
}

void apply_json(AgentConfig& cfg, const std::string& json) {
  if (json.empty()) return;
  auto s = json_string(json, "server_url");
  if (!s.empty()) cfg.server_url = s;
  s = json_string(json, "agent_token");
  if (!s.empty()) cfg.agent_token = s;
  s = json_string(json, "INVENTORY_SERVER");
  if (!s.empty()) cfg.server_url = s;
  s = json_string(json, "AGENT_TOKEN");
  if (!s.empty()) cfg.agent_token = s;
  s = json_string(json, "agent_version");
  if (!s.empty()) cfg.agent_version = s;
  s = json_string(json, "profile");
  if (!s.empty()) cfg.profile = s;
  cfg.silent = json_bool(json, "silent", cfg.silent);
  cfg.helpdesk_shortcut = json_bool(json, "helpdesk_shortcut", cfg.helpdesk_shortcut);
  cfg.software_max = json_int(json, "software_max", cfg.software_max);

  auto limits = extract_object(json, "limits");
  if (!limits.empty()) {
    cfg.software_max = json_int(limits, "software_max", cfg.software_max);
    cfg.services_max = json_int(limits, "services_max", cfg.services_max);
    cfg.patches_max = json_int(limits, "patches_max", cfg.patches_max);
  }
  apply_modules(cfg.modules, extract_object(json, "modules"));
}

std::string slot_json() {
  // Marker strings also exist as short C-literals in the PE; pick the widest span.
  const char* best_b = nullptr;
  const char* best_e = nullptr;
  size_t best_cap = 0;
  for (size_t i = 0; i + 21 < kConfigSlotBytes; ++i) {
    if (std::memcmp(CORAX_CONFIG_SLOT + i, "<<<CORAX_CFG_BEGIN>>>", 21) != 0) continue;
    const char* b = CORAX_CONFIG_SLOT + i;
    const char* e = find_bytes(b + 21, kConfigSlotBytes - (i + 21), "<<<CORAX_CFG_END>>>");
    if (!e) continue;
    size_t cap = (size_t)(e - (b + 21));
    if (cap > best_cap) {
      best_cap = cap;
      best_b = b;
      best_e = e;
    }
  }
  if (!best_b || !best_e || best_cap < 8) return {};
  const char* begin = best_b + 21;
  std::string raw(begin, best_e);
  while (!raw.empty() && (raw.back() == '\0' || raw.back() == ' ')) raw.pop_back();
  return util::trim(raw);
}

}  // namespace

AgentConfig load_agent_config() {
  AgentConfig cfg;

  // Public sidecar configuration. Portable bundles keep the token out of this
  // file; old agent.json files with agent_token remain supported.
  std::string side = util::read_file_utf8(util::exe_dir() + "\\agent.json");
  if (side.empty()) side = util::read_file_utf8(util::exe_dir() + "\\agent_config.json");
  apply_json(cfg, side);

  // New portable flow: a one-time provisioning file is converted to a
  // machine-bound Windows DPAPI credential on first launch.
  auto secure_token = load_or_provision_agent_token(util::exe_dir());
  if (!secure_token.empty()) cfg.agent_token = secure_token;

  auto env_server = util::getenv_utf8("INVENTORY_SERVER");
  auto env_token = util::getenv_utf8("AGENT_TOKEN");
  if (cfg.server_url.empty() && !env_server.empty()) cfg.server_url = env_server;
  if (cfg.agent_token.empty() && !env_token.empty()) cfg.agent_token = env_token;

  // Stamped PE slot always wins (panel-built EXE).
  auto slot = slot_json();
  if (!slot.empty() && slot != "{}") apply_json(cfg, slot);

  while (!cfg.server_url.empty() && (cfg.server_url.back() == '/' || cfg.server_url.back() == '\\')) {
    cfg.server_url.pop_back();
  }
  return cfg;
}

std::string modules_enabled_csv(const AgentModules& m) {
  std::string out;
  auto add = [&](const char* name, bool on) {
    if (!on) return;
    if (!out.empty()) out += ',';
    out += name;
  };
  add("patches", m.patches);
  add("network", m.network);
  add("domain_sessions", m.domain_sessions);
  add("bitlocker", m.bitlocker);
  add("tpm_secureboot", m.tpm_secureboot);
  add("antivirus", m.antivirus);
  add("startup", m.startup);
  add("services", m.services);
  add("storage_health", m.storage_health);
  add("battery", m.battery);
  add("windows_features", m.windows_features);
  add("office", m.office);
  add("usb_history", m.usb_history);
  add("docker_wsl", m.docker_wsl);
  return out;
}

namespace {

std::string modules_object(const std::string& body) {
  const std::string key = "\"modules\"";
  const auto at = body.find(key);
  if (at == std::string::npos) return {};
  const auto brace = body.find('{', at + key.size());
  if (brace == std::string::npos || brace > at + key.size() + 16) return {};
  const auto end = body.find('}', brace);
  if (end == std::string::npos || end - brace > 2000) return {};
  return body.substr(brace, end - brace + 1);
}

bool json_bool_at(const std::string& body, const char* name, bool& out) {
  const std::string needle = std::string("\"") + name + "\"";
  const auto pos = body.find(needle);
  if (pos == std::string::npos) return false;
  const auto colon = body.find(':', pos + needle.size());
  if (colon == std::string::npos || colon > pos + needle.size() + 4) return false;
  const auto tru = body.find("true", colon);
  const auto fal = body.find("false", colon);
  if (tru != std::string::npos && tru < colon + 8) {
    out = true;
    return true;
  }
  if (fal != std::string::npos && fal < colon + 8) {
    out = false;
    return true;
  }
  return false;
}

}  // namespace

void apply_directive_modules(AgentModules& modules, const std::string& directive_body) {
  const std::string slice = modules_object(directive_body);
  if (slice.empty()) return;
  bool value = false;
  if (json_bool_at(slice, "patches", value)) modules.patches = value;
  if (json_bool_at(slice, "network", value)) modules.network = value;
  if (json_bool_at(slice, "domain_sessions", value)) modules.domain_sessions = value;
  if (json_bool_at(slice, "bitlocker", value)) modules.bitlocker = value;
  if (json_bool_at(slice, "tpm_secureboot", value)) modules.tpm_secureboot = value;
  if (json_bool_at(slice, "antivirus", value)) modules.antivirus = value;
  if (json_bool_at(slice, "startup", value)) modules.startup = value;
  if (json_bool_at(slice, "services", value)) modules.services = value;
  if (json_bool_at(slice, "storage_health", value)) modules.storage_health = value;
  if (json_bool_at(slice, "battery", value)) modules.battery = value;
  if (json_bool_at(slice, "windows_features", value)) modules.windows_features = value;
  if (json_bool_at(slice, "office", value)) modules.office = value;
  if (json_bool_at(slice, "usb_history", value)) modules.usb_history = value;
  if (json_bool_at(slice, "docker_wsl", value)) modules.docker_wsl = value;
}
