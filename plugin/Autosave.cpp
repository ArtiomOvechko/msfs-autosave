#define NOMINMAX
#include <MSFS/MSFS.h>
#include <MSFS/MSFS_WindowsTypes.h>
#include <MSFS/MSFS_CommBus.h>
#include <SimConnect.h>

#include <algorithm>
#include <cerrno>
#include <cctype>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include "FlightFile.h"
#include "WeatherSnapshot.h"

namespace {
constexpr char commandEvent[] = "msfs.autosave.command";
constexpr char statusEvent[] = "msfs.autosave.status";
constexpr char settingsPath[] = "/work/autosave-settings.txt";
constexpr char latestPath[] = "/work/autosave-latest.txt";
constexpr char workPrefix[] = "/work/";

enum Event : DWORD {
    Tick = 1, Simulation, Pause, Saved, Loaded,
    SetYear, SetDay, SetHour, SetMinute, ZeroSeconds
};
constexpr DWORD weatherDefinition = 11, weatherRequest = 12;

struct Settings {
    int minutes = 5;
    bool enabled = true;
    bool increment = false;
    bool keepTime = false;
    bool keepWeather = false;
};

struct Save {
    std::string name;
    uint64_t fingerprint = 0;
    bool keepTime = false;
    std::string folder;

    std::string relativePath() const {
        return (folder.empty() ? "" : folder + "/") + name;
    }

    std::string flightPath() const { return workPrefix + relativePath(); }
    std::string policyPath() const { return flightPath() + ".policy"; }
};

struct Request {
    std::string name;
    int remaining = 0;
    DWORD packet = 0;
    std::string folder;
};

HANDLE connection = 0;
Settings settings;
Save latest;
Request saving;
bool running = false, paused = true;
bool saveConfirmed = false;
uint64_t previousFlight = 0, observedFlight = 0;
bool hadPreviousFlight = false, observedNewFlight = false;
bool preserveTime = false, preserveWeather = false;
weather_snapshot::Profile weatherProfile;
std::string pendingWeather;
bool listening = false;
int elapsed = 0;
bool applyLiveTime = false;
unsigned sequence = 0;
std::string result;

std::string workPath(const std::string& name) { return workPrefix + name; }

std::string timestamp() {
    const auto now = std::time(nullptr);
    char value[30];
    const auto utc = std::gmtime(&now);
    if (!utc || !std::strftime(value, sizeof value, "%Y%m%d-%H%M%S", utc)) return {};
    return value;
}

bool isSaveName(const std::string& name) {
    if (name == "Autosave.FLT") return true;
    if (name.compare(0, 9, "Autosave-") || name.size() < 14 || name.size() > 70 ||
        name.compare(name.size() - 4, 4, ".FLT")) return false;
    return name.find_first_not_of("0123456789-", 9) >= name.size() - 4;
}

bool readSaveRecord(const std::string& path, Save& save) {
    std::string data;
    char name[72], folder[72] = {};
    unsigned long long hash;
    int keepTime;
    if (!flight_file::read(path, data, 256)) return false;
    const int fields = std::sscanf(data.c_str(), "%71s %llu %d %71s", name, &hash, &keepTime, folder);
    if (fields < 3 || !isSaveName(name) ||
        (fields == 4 && !isSaveName(std::string(folder) + ".FLT"))) return false;
    save = {name, hash, keepTime != 0, folder};
    return true;
}

std::string saveRecord(const Save& save) {
    auto record = save.name + " " + std::to_string(save.fingerprint) + " " +
                  (save.keepTime ? "1" : "0");
    if (!save.folder.empty()) record += " " + save.folder;
    return record + "\n";
}

void loadState() {
    std::string data;
    int minutes, enabled, increment, keepTime, keepWeather;
    if (flight_file::read(settingsPath, data, 128) &&
        std::sscanf(data.c_str(), "%d %d %d %d %d", &minutes, &enabled, &increment, &keepTime, &keepWeather) == 5 &&
        minutes >= 1 && minutes <= 60) {
        settings = {minutes, enabled != 0, increment != 0, keepTime != 0, keepWeather != 0};
    }
    if (readSaveRecord(latestPath, latest) &&
        !flight_file::read(latest.policyPath(), data, 256) &&
        flight_file::read(latest.flightPath(), data) &&
        flight_file::fingerprint(data) == latest.fingerprint) {
        flight_file::write(latest.policyPath(), saveRecord(latest));
    }
}

void saveSettings() {
    char data[64];
    std::snprintf(data, sizeof data, "%d %d %d %d %d\n", settings.minutes,
                  settings.enabled, settings.increment, settings.keepTime, settings.keepWeather);
    elapsed = 0;
    result = flight_file::write(settingsPath, data) ? "Settings saved." : "Settings changed for this session only.";
}

void publish() {
    char state[100];
    if (saving.remaining) std::strcpy(state, "Waiting for the simulator to save…");
    else if (applyLiveTime) std::strcpy(state, "Waiting to apply current time…");
    else if (!connection) std::strcpy(state, "SimConnect is unavailable.");
    else if (!settings.enabled) std::strcpy(state, "Autosave is off.");
    else if (!running || paused) std::strcpy(state, "Waiting for an unpaused flight.");
    else {
        const int seconds = settings.minutes * 60 - elapsed;
        std::snprintf(state, sizeof state, "Next autosave in %d:%02d", seconds / 60, seconds % 60);
    }
    char json[1024];
    const int size = std::snprintf(json, sizeof json,
        "{\"enabled\":%s,\"increment\":%s,\"time\":%s,\"weather\":%s,\"minutes\":%d,"
        "\"state\":\"%s\",\"result\":\"%s\"}",
        settings.enabled ? "true" : "false", settings.increment ? "true" : "false",
        settings.keepTime ? "true" : "false", settings.keepWeather ? "true" : "false", settings.minutes,
        state, result.c_str());
    if (size > 0 && static_cast<size_t>(size) < sizeof json) {
        fsCommBusCall(statusEvent, json, size, FsCommBusBroadcast_JS);
    }
}

void beginSave() {
    elapsed = 0;
    std::string name = "Autosave.FLT";
    std::string folder;
    if (settings.increment) {
        const auto stamp = timestamp();
        if (stamp.empty()) {
            result = "The simulator clock is unavailable for naming this save.";
            return;
        }
        do {
            folder = "Autosave-" + stamp + "-" + std::to_string(++sequence);
            if (mkdir(workPath(folder).c_str(), 0700) == 0) break;
            if (errno != EEXIST) {
                result = "Could not create the dated save folder.";
                return;
            }
        } while (true);
        name = folder + ".FLT";
    }
    const auto path = Save{name, 0, false, folder}.flightPath();
    std::string before;
    hadPreviousFlight = folder.empty() && flight_file::read(path, before);
    previousFlight = hadPreviousFlight ? flight_file::fingerprint(before) : 0;
    observedNewFlight = false;
    if (FAILED(SimConnect_FlightSave(connection, path.c_str(), "Autosave", "Saved by MSFS Autosave", 0))) {
        if (!folder.empty()) rmdir(workPath(folder).c_str());
        result = "The simulator rejected the save request.";
        return;
    }
    saving = {name, 20, 0, folder};
    SimConnect_GetLastSentPacketID(connection, &saving.packet);
    saveConfirmed = false;
    preserveTime = settings.keepTime;
    preserveWeather = settings.keepWeather;
    pendingWeather = preserveWeather ? weatherProfile.preset(std::time(nullptr)) : std::string{};
    result.clear();
}

void removeWeatherSave(const Save& save) {
    const auto folder = workPath(save.folder);
    std::remove(save.flightPath().c_str());
    std::remove(save.policyPath().c_str());
    std::remove((folder + "/Weather.wpr").c_str());
    rmdir(folder.c_str());
}

void finishSave() {
    Save completed = {saving.name, 0, preserveTime, saving.folder};
    const auto path = completed.flightPath();
    std::string bytes;
    if (!flight_file::read(path, bytes) || bytes.empty()) return;
    const auto fingerprint = flight_file::fingerprint(bytes);
    if (!saveConfirmed) {
        if (hadPreviousFlight && fingerprint == previousFlight) return;
        if (!observedNewFlight || observedFlight != fingerprint) {
            observedNewFlight = true;
            observedFlight = fingerprint;
            return;
        }
    }
    auto weather = flight_file::applyPolicies(path, bytes, preserveTime, preserveWeather,
                                               false, !pendingWeather.empty());
    bool captured = false;
    if (weather == flight_file::Weather::LiveCannotFreeze && !pendingWeather.empty()) {
        const auto preset = workPath(completed.folder.empty() ? "Weather.wpr" : completed.folder + "/Weather.wpr");
        if (flight_file::write(preset, pendingWeather)) {
            captured = flight_file::applyPolicies(path, bytes, preserveTime, false, true) ==
                       flight_file::Weather::Captured;
        }
        if (!captured) flight_file::applyPolicies(path, bytes, preserveTime, true);
    }
    completed.fingerprint = flight_file::fingerprint(bytes);
    const auto record = saveRecord(completed);
    result = "Saved " + completed.name + ".";
    if (weather == flight_file::Weather::LiveCannotFreeze) {
        result += captured ? " Saved an approximate local weather preset."
                           : " Weather capture was unavailable. This save uses Live Weather.";
    } else if (weather == flight_file::Weather::WriteFailed) {
        result += " The flight's time or weather policy could not be written.";
    } else if (weather != flight_file::Weather::Ready) {
        result += " The weather policy could not be applied.";
    }
    if (!flight_file::write(completed.policyPath(), record)) {
        result += " The save's time policy could not be stored separately.";
    }
    if (flight_file::write(latestPath, record)) {
        if (!latest.folder.empty() && latest.name == saving.name && saving.name == "Autosave.FLT") {
            removeWeatherSave(latest);
        }
    } else {
        result += " The latest-save record could not be persisted.";
    }
    latest = completed;
    pendingWeather.clear();
    saving = {};
}

void onFlightLoaded(std::string path) {
    elapsed = 0;
    applyLiveTime = false;
    weatherProfile.clear();

    std::replace(path.begin(), path.end(), '\\', '/');
    std::string normalized = path;
    for (char& ch : normalized) ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
    const std::string workFolder = "/msfs-autosave/work/";
    const auto folderAt = normalized.rfind(workFolder);
    if (folderAt != std::string::npos) path.erase(0, folderAt + workFolder.size());
    else if (normalized.compare(0, sizeof workPrefix - 1, workPrefix) == 0) path.erase(0, sizeof workPrefix - 1);
    else return;

    const auto slash = path.find('/');
    if (slash != std::string::npos && !isSaveName(path.substr(0, slash) + ".FLT")) return;
    if (!isSaveName(path.substr(slash == std::string::npos ? 0 : slash + 1))) return;
    Save loaded;
    if (!readSaveRecord(workPath(path) + ".policy", loaded)) loaded = latest;
    if (loaded.relativePath() != path || loaded.keepTime) return;
    std::string bytes;
    applyLiveTime = flight_file::read(loaded.flightPath(), bytes) &&
                    flight_file::fingerprint(bytes) == loaded.fingerprint;
}

bool setCurrentTime() {
    const auto now = std::time(nullptr);
    const auto utc = std::gmtime(&now);
    if (!utc) return false;
    const DWORD values[] = {static_cast<DWORD>(utc->tm_year + 1900), static_cast<DWORD>(utc->tm_yday + 1),
                            static_cast<DWORD>(utc->tm_hour), static_cast<DWORD>(utc->tm_min), 0};
    for (DWORD i = 0; i < 5; ++i) {
        if (FAILED(SimConnect_TransmitClientEvent(connection, SIMCONNECT_OBJECT_ID_USER, SetYear + i,
                values[i], SIMCONNECT_GROUP_PRIORITY_HIGHEST, SIMCONNECT_EVENT_FLAG_GROUPID_IS_PRIORITY))) {
            return false;
        }
    }
    return true;
}

void tick() {
    if (saving.remaining) {
        if (saveConfirmed || saving.remaining <= 17) finishSave();
        if (saving.remaining && --saving.remaining == 0) {
            if (!saving.folder.empty()) rmdir(workPath(saving.folder).c_str());
            pendingWeather.clear();
            saving = {};
            result = "The simulator did not confirm a readable save in the Autosave folder.";
        }
    } else if (applyLiveTime) {
        if (running) {
            result = setCurrentTime() ? "Applied current time to the loaded autosave."
                                      : "Current time could not be applied.";
            applyLiveTime = false;
        }
    } else if (settings.enabled && running && !paused && ++elapsed >= settings.minutes * 60) {
        beginSave();
    }
    publish();
}

void CALLBACK dispatch(SIMCONNECT_RECV* message, DWORD size, void*) {
    if (message->dwID == SIMCONNECT_RECV_ID_EVENT && size >= sizeof(SIMCONNECT_RECV_EVENT)) {
        const auto* event = static_cast<SIMCONNECT_RECV_EVENT*>(message);
        switch (event->uEventID) {
        case Tick: tick(); break;
        case Simulation:
            running = event->dwData != 0;
            if (!running) {
                elapsed = 0;
                weatherProfile.clear();
            }
            break;
        case Pause: paused = event->dwData != 0; break;
        }
    } else if (message->dwID == SIMCONNECT_RECV_ID_EVENT_FILENAME && size >= sizeof(SIMCONNECT_RECV_EVENT_FILENAME)) {
        const auto* event = static_cast<SIMCONNECT_RECV_EVENT_FILENAME*>(message);
        const std::string path(event->szFileName, strnlen(event->szFileName, sizeof event->szFileName));
        const std::string name = path.substr(path.find_last_of("/\\") + 1);
        if (event->uEventID == Saved && saving.remaining && name == saving.name) saveConfirmed = true;
        if (event->uEventID == Loaded) onFlightLoaded(path);
    } else if (message->dwID == SIMCONNECT_RECV_ID_SIMOBJECT_DATA &&
               size >= sizeof(SIMCONNECT_RECV_SIMOBJECT_DATA) - sizeof(DWORD) + sizeof(weather_snapshot::Conditions)) {
        const auto* event = static_cast<SIMCONNECT_RECV_SIMOBJECT_DATA*>(message);
        if (running && !paused && !applyLiveTime && event->dwRequestID == weatherRequest &&
            event->dwDefineID == weatherDefinition) {
            weather_snapshot::Conditions sample;
            std::memcpy(&sample, &event->dwData, sizeof sample);
            weatherProfile.observe(sample, std::time(nullptr));
        }
    } else if (message->dwID == SIMCONNECT_RECV_ID_EXCEPTION && size >= sizeof(SIMCONNECT_RECV_EXCEPTION)) {
        const auto* error = static_cast<SIMCONNECT_RECV_EXCEPTION*>(message);
        if (saving.remaining && saving.packet && error->dwSendID == saving.packet) {
            if (!saving.folder.empty()) rmdir(workPath(saving.folder).c_str());
            pendingWeather.clear();
            saving = {};
            result = "The simulator reported an error while saving.";
        }
    }
}

void receive(const char* data, unsigned size, void*) {
    if (!data || !size || size > 64) return;
    std::string command(data, size);
    if (command.back() == '\0') command.pop_back();
    if (command == "enabled=0" || command == "enabled=1") {
        settings.enabled = command.back() == '1';
        saveSettings();
    } else if (command == "increment=0" || command == "increment=1") {
        settings.increment = command.back() == '1';
        saveSettings();
    } else if (command == "time=0" || command == "time=1") {
        settings.keepTime = command.back() == '1';
        saveSettings();
    } else if (command == "weather=0" || command == "weather=1") {
        settings.keepWeather = command.back() == '1';
        saveSettings();
    } else if (command.compare(0, 8, "minutes=") == 0) {
        const char* value = command.c_str() + 8;
        char* end = nullptr;
        const long minutes = std::strtol(value, &end, 10);
        if (end == command.c_str() + command.size() && minutes >= 1 && minutes <= 60) {
            settings.minutes = static_cast<int>(minutes);
            saveSettings();
        }
    }
    publish();
}

void subscribeToWeather() {
    const char* variables[][2] = {
        {"PLANE LATITUDE", "degrees"}, {"PLANE LONGITUDE", "degrees"}, {"PLANE ALTITUDE", "meters"},
        {"AMBIENT WIND DIRECTION", "degrees"}, {"AMBIENT WIND VELOCITY", "knots"},
        {"SEA LEVEL PRESSURE", "millibars"}, {"AMBIENT TEMPERATURE", "celsius"},
        {"AMBIENT IN CLOUD", "bool"}, {"AMBIENT PRECIP RATE", "millimeters of water"},
        {"AMBIENT PRECIP STATE", "mask"}
    };
    for (const auto& variable : variables) {
        if (FAILED(SimConnect_AddToDataDefinition(connection, weatherDefinition, variable[0], variable[1],
                                                  SIMCONNECT_DATATYPE_FLOAT64))) return;
    }
    SimConnect_RequestDataOnSimObject(connection, weatherRequest, weatherDefinition, SIMCONNECT_OBJECT_ID_USER,
                                      SIMCONNECT_PERIOD_SECOND);
}
}

extern "C" MSFS_CALLBACK void module_init() {
    listening = fsCommBusRegister(commandEvent, receive);
    if (!listening) std::fputs("Autosave: could not register the toolbar communication event.\n", stderr);
    loadState();
    if (FAILED(SimConnect_Open(&connection, "MSFS Autosave", nullptr, 0, 0, 0))) {
        std::fputs("Autosave: could not open SimConnect.\n", stderr);
        connection = 0;
        return;
    }
    const bool subscribed =
        SUCCEEDED(SimConnect_SubscribeToSystemEvent(connection, Tick, "1sec")) &&
        SUCCEEDED(SimConnect_SubscribeToSystemEvent(connection, Simulation, "Sim")) &&
        SUCCEEDED(SimConnect_SubscribeToSystemEvent(connection, Pause, "Pause")) &&
        SUCCEEDED(SimConnect_SubscribeToSystemEvent(connection, Saved, "FlightSaved")) &&
        SUCCEEDED(SimConnect_SubscribeToSystemEvent(connection, Loaded, "FlightLoaded"));
    if (!subscribed || FAILED(SimConnect_CallDispatch(connection, dispatch, nullptr))) {
        std::fputs("Autosave: could not start receiving SimConnect events.\n", stderr);
        SimConnect_Close(connection);
        connection = 0;
        return;
    }
    const char* clockEvents[] = {"ZULU_YEAR_SET", "ZULU_DAY_SET", "ZULU_HOURS_SET", "ZULU_MINUTES_SET", "CLOCK_SECONDS_ZERO"};
    for (DWORD i = 0; i < 5; ++i) SimConnect_MapClientEventToSimEvent(connection, SetYear + i, clockEvents[i]);
    subscribeToWeather();
    if (listening) std::fputs("Autosave: module initialized and toolbar listener registered.\n", stderr);
}

extern "C" MSFS_CALLBACK void module_deinit() {
    if (listening) fsCommBusUnregister(commandEvent, receive);
    if (connection) SimConnect_Close(connection);
    connection = 0;
    listening = false;
    saving = {};
    applyLiveTime = false;
    running = false;
    paused = true;
    elapsed = 0;
    weatherProfile.clear();
    pendingWeather.clear();
}
