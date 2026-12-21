#pragma once

#include "json_writer.hpp"

#include <string>

// Read-only disk summary. No ATA/NVMe writes, no self-tests, no firmware commands.
struct DiskSummary {
  int index = -1;
  bool opened = false;
  std::string serial;
  std::string model;
  std::string bus;
  std::string health;  // good, caution, bad, unknown
  bool temp_ok = false;
  int temperature_c = 0;
  bool wear_ok = false;
  int wear_percent = 0;
  bool health_percent_ok = false;
  int health_percent = 0;
  bool hours_ok = false;
  int power_on_hours = 0;
  bool cycles_ok = false;
  int power_cycles = 0;
  bool realloc_ok = false;
  int reallocated = 0;
  bool pending_ok = false;
  int pending = 0;
  bool spare_ok = false;
  int available_spare = 0;
};

void reset_disk_summary_budget();
DiskSummary read_disk_summary(int index);
bool disk_summary_verdict(const DiskSummary& row);
void write_disk_summary(JsonWriter& j, const DiskSummary& row);
