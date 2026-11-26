#pragma once

#include <cstdint>
#include <cstdio>
#include <string>

namespace flight_file {
inline bool read(const std::string& path, std::string& bytes, size_t limit = 4 * 1024 * 1024) {
    FILE* file = std::fopen(path.c_str(), "rb");
    if (!file) return false;
    bytes.clear();
    char buffer[4096];
    size_t count;
    while ((count = std::fread(buffer, 1, sizeof buffer, file)) != 0) {
        if (count > limit - bytes.size()) {
            std::fclose(file);
            return false;
        }
        bytes.append(buffer, count);
    }
    const bool ok = !std::ferror(file);
    std::fclose(file);
    return ok;
}

inline bool write(const std::string& path, const std::string& bytes) {
    const std::string temp = path + ".tmp";
    FILE* file = std::fopen(temp.c_str(), "wb");
    if (!file) return false;
    const bool written = std::fwrite(bytes.data(), 1, bytes.size(), file) == bytes.size();
    const bool closed = std::fclose(file) == 0;
    if (written && closed && std::rename(temp.c_str(), path.c_str()) == 0) return true;
    std::remove(temp.c_str());
    return false;
}

inline uint64_t fingerprint(const std::string& bytes) {
    uint64_t hash = 14695981039346656037ULL;
    for (unsigned char byte : bytes) {
        hash ^= byte;
        hash *= 1099511628211ULL;
    }
    return hash;
}

inline std::u16string lowerTrim(std::u16string text) {
    const auto first = text.find_first_not_of(u" \t\r\n");
    if (first == text.npos) return {};
    text = text.substr(first, text.find_last_not_of(u" \t\r\n") - first + 1);
    for (auto& ch : text) {
        if (ch >= u'A' && ch <= u'Z') ch += u'a' - u'A';
    }
    return text;
}

enum class Weather { Ready, LiveCannotFreeze, Captured, MissingSection, WriteFailed };

inline Weather applyPolicies(const std::string& path, std::string& bytes, bool keepTime,
                             bool keepPreset, bool captureLive = false,
                             bool deferLive = false) {
    const bool little = bytes.compare(0, 2, "\xff\xfe") == 0;
    const bool big = bytes.compare(0, 2, "\xfe\xff") == 0;
    const bool wide = little || big;
    const size_t bom = wide ? 2 : (bytes.compare(0, 3, "\xef\xbb\xbf") == 0 ? 3 : 0);
    if (wide && bytes.size() % 2) return Weather::MissingSection;

    std::u16string text;
    text.reserve((bytes.size() - bom) / (wide ? 2 : 1));
    for (size_t i = bom; i < bytes.size();) {
        const auto first = static_cast<unsigned char>(bytes[i++]);
        if (wide) {
            const auto second = static_cast<unsigned char>(bytes[i++]);
            text.push_back(little ? first | (second << 8) : (first << 8) | second);
        } else {
            text.push_back(first);
        }
    }

    const std::u16string newline = text.find(u"\r\n") != text.npos ? u"\r\n" : u"\n";
    struct Entry {
        const char16_t* key;
        const char16_t* setting;
        bool found = false;
    };
    Entry changes[] = {
        {u"UseLiveWeather", captureLive ? u"False" : u"True"},
        {u"UseWeatherFile", captureLive ? u"True" : u"False"},
        {u"WeatherPresetFile", captureLive ? u".\\Weather.wpr" : u""},
        {u"WeatherCanBeLive", captureLive ? u"False" : u"True"},
    };
    bool inWeather = false;
    bool inSavedTime = false;
    bool foundWeather = false;
    bool live = true;
    bool hasLiveFlag = false;
    bool hasPreset = false;
    std::u16string revised;
    revised.reserve(text.size());
    for (size_t start = 0; start < text.size();) {
        const auto newlineAt = text.find(u'\n', start);
        const size_t end = newlineAt == text.npos ? text.size() : newlineAt + 1;
        const auto line = text.substr(start, end - start);
        const auto normalized = lowerTrim(line);
        if (!normalized.empty() && normalized.front() == u'[') {
            if (inWeather && !keepPreset) {
                for (auto& entry : changes) {
                    if (!entry.found) revised += std::u16string(entry.key) + u"=" + entry.setting + newline;
                }
            }
            inWeather = normalized == u"[weather]";
            inSavedTime = !keepTime && normalized == u"[datetimeseason]";
            if (inWeather && foundWeather) return Weather::MissingSection;
            foundWeather |= inWeather;
        }
        const auto equals = line.find(u'=');
        bool updated = false;
        if (inWeather && equals != line.npos) {
            const auto key = lowerTrim(line.substr(0, equals));
            for (auto& entry : changes) {
                if (key != lowerTrim(entry.key)) continue;
                if (key == u"useliveweather") {
                    const auto value = lowerTrim(line.substr(equals + 1));
                    live = value != u"false" && value != u"0";
                    hasLiveFlag = true;
                } else if (key == u"weatherpresetfile") {
                    hasPreset |= !lowerTrim(line.substr(equals + 1)).empty();
                } else if (key == u"useweatherfile") {
                    const auto value = lowerTrim(line.substr(equals + 1));
                    hasPreset |= value == u"true" || value == u"1";
                }
                if (!keepPreset) {
                    revised += line.substr(0, equals + 1) + entry.setting + newline;
                    entry.found = updated = true;
                }
                break;
            }
        }
        if (!updated && !inSavedTime) revised += line;
        start = end;
    }
    if (inWeather && !keepPreset) {
        if (revised.back() != u'\n') revised += newline;
        for (const auto& entry : changes) {
            if (!entry.found) revised += std::u16string(entry.key) + u"=" + entry.setting + newline;
        }
    }

    const bool needsCapture = keepPreset && (!hasPreset || (hasLiveFlag && live));
    if (needsCapture && deferLive) return Weather::LiveCannotFreeze;
    if (!foundWeather && captureLive) {
        revised += newline + u"[Weather]" + newline;
        for (const auto& entry : changes) {
            revised += std::u16string(entry.key) + u"=" + entry.setting + newline;
        }
        foundWeather = true;
    }
    std::string output = bytes.substr(0, bom);
    output.reserve(bom + revised.size() * (wide ? 2 : 1));
    for (char16_t ch : revised) {
        if (big) output.push_back(static_cast<char>(ch >> 8));
        output.push_back(static_cast<char>(ch & 0xff));
        if (little) output.push_back(static_cast<char>(ch >> 8));
    }
    if (output != bytes && !write(path, output)) return Weather::WriteFailed;
    bytes = std::move(output);
    if (needsCapture) return Weather::LiveCannotFreeze;
    if (!foundWeather) return Weather::MissingSection;
    return captureLive ? Weather::Captured : Weather::Ready;
}
}
