#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <string>

namespace weather_snapshot {
constexpr int layerHeight = 500;
constexpr int maxLayer = 50;

// Matches the order and FLOAT64 types in the SimConnect definition.
struct Conditions {
    double latitude, longitude, altitude, windDirection, windSpeed, pressure, temperature;
    double inCloud, precipitation, precipitationState;
};

struct Sample {
    Conditions conditions{};
    double received = 0;
    bool valid = false;
};

class Profile {
    std::array<Sample, maxLayer + 1> layers{};
    Sample latest{};

    static bool nearby(const Sample& a, const Sample& b) {
        constexpr double radians = 0.017453292519943295;
        const double north = (a.conditions.latitude - b.conditions.latitude) * radians;
        const double east = std::remainder(a.conditions.longitude - b.conditions.longitude, 360.0) *
                            radians * std::cos(b.conditions.latitude * radians);
        // Keep only observations within roughly 25 km of the save.
        return north * north + east * east <= 0.00392 * 0.00392;
    }

public:
    void clear() {
        layers = {};
        latest = {};
    }

    void observe(const Conditions& c, double now) {
        if (!(std::abs(c.latitude) <= 90 && std::abs(c.longitude) <= 180 &&
              c.altitude >= -500 && c.altitude < (maxLayer + 1) * layerHeight &&
              c.windDirection >= 0 && c.windDirection <= 360 &&
              c.windSpeed >= 0 && c.windSpeed <= 300 && c.pressure >= 500 && c.pressure <= 1300 &&
              c.temperature >= -100 && c.temperature <= 70)) return;
        latest = {c, now, true};
        layers[static_cast<int>(std::max(0.0, c.altitude)) / layerHeight] = latest;
    }

    std::string preset(double now) const {
        if (!latest.valid || now < latest.received || now - latest.received > 5) return {};
        const auto& c = latest.conditions;
        std::string xml = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
            "<SimBase.Document Type=\"WeatherPreset\" version=\"1,3\">\n"
            "<Descr>AceXML Document</Descr>\n<WeatherPreset.Preset>\n"
            "<Name>Autosave Weather Snapshot</Name>\n<IsAltitudeAMGL>False</IsAltitudeAMGL>\n";
        char values[256];
        // The common SimVars give local temperature. Estimate its sea-level equivalent.
        std::snprintf(values, sizeof values,
            "<MSLPressure Value=\"%.1f\" Unit=\"pa\"/>\n<MSLTemperature Value=\"%.2f\" Unit=\"k\"/>\n",
            c.pressure * 100.0, c.temperature + 273.15 + std::clamp(c.altitude, -500.0, 11000.0) * 0.0065);
        xml += values;
        if ((c.precipitationState == 4 || c.precipitationState == 8) && c.precipitation > 0) {
            std::snprintf(values, sizeof values,
                "<Precipitations Value=\"%.2f\" Unit=\"mm/h\"/>\n<PrecipitationType>%s</PrecipitationType>\n",
                std::min(c.precipitation, 100.0), c.precipitationState == 8 ? "SNOW" : "RAIN");
            xml += values;
        }
        int cloudBase = -1;
        for (int i = 0; i <= maxLayer + 1; ++i) {
            const auto& sample = layers[std::min(i, maxLayer)];
            const bool usable = i <= maxLayer && sample.valid && now >= sample.received &&
                                now - sample.received <= 300 && nearby(sample, latest);
            if (usable) {
                const auto& wind = sample.conditions;
                std::snprintf(values, sizeof values,
                    "<WindLayer><WindLayerAltitude Value=\"%.1f\" Unit=\"m\"/>"
                    "<WindLayerAngle Value=\"%.1f\" Unit=\"degrees\"/>"
                    "<WindLayerSpeed Value=\"%.2f\" Unit=\"knts\"/></WindLayer>\n",
                    std::max(0.0, wind.altitude), wind.windDirection, wind.windSpeed);
                xml += values;
            }
            if (usable && sample.conditions.inCloud != 0) {
                if (cloudBase < 0) cloudBase = i * layerHeight;
            } else if (cloudBase >= 0) {
                // In-cloud observations constrain altitude, but do not report coverage.
                std::snprintf(values, sizeof values,
                    "<CloudLayer><CloudLayerAltitudeBot Value=\"%d\" Unit=\"m\"/>"
                    "<CloudLayerAltitudeTop Value=\"%d\" Unit=\"m\"/>"
                    "<CloudLayerDensity Value=\"0.6\" Unit=\"(0 - 1)\"/>"
                    "<CloudLayerScattering Value=\"0.4\" Unit=\"(0 - 1)\"/></CloudLayer>\n",
                    cloudBase, i * layerHeight);
                xml += values;
                cloudBase = -1;
            }
        }
        return xml + "</WeatherPreset.Preset>\n</SimBase.Document>\n";
    }
};
}
