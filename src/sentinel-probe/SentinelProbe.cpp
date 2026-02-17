#include <iostream>
#include <vector>
#include <string>
#include <atomic>
#include <map>
#include "platform.h"

/**
 * Sentinel Probe - DeckLink SDI Signal Detector
 * ----------------------------------------------
 * Outputs a single JSON array of all detected DeckLink devices.
 * Includes signal status, temperature, and PCIe depth.
 *
 * Usage: sentinel-probe --json
 */

struct FourCCNameMapping {
    uint32_t fourcc;
    const char* name;
};

static FourCCNameMapping kPixelFormatMappings[] = {
    { bmdFormat8BitYUV,     "8-bit YUV" },
    { bmdFormat10BitYUV,    "10-bit YUV" },
    { bmdFormat8BitARGB,    "8-bit ARGB" },
    { bmdFormat8BitBGRA,    "8-bit BGRA" },
    { bmdFormat10BitRGB,    "10-bit RGB" },
    { bmdFormat12BitRGB,    "12-bit RGB" },
    { bmdFormatH265,        "H.265" },
    { 0, NULL }
};

static const char* getFourCCName(FourCCNameMapping* mappings, uint32_t fourcc) {
    while (mappings->name != NULL) {
        if (mappings->fourcc == fourcc) return mappings->name;
        ++mappings;
    }
    return "Unknown";
}

std::string getDisplayModeName(IDeckLinkStatus* deckLinkStatus, BMDDisplayMode displayMode) {
    IDeckLinkInput*       deckLinkInput = NULL;
    IDeckLinkDisplayMode* deckLinkDisplayMode = NULL;
    dlstring_t            displayModeString;
    std::string           modeName = "No Signal";

    if (deckLinkStatus->QueryInterface(IID_IDeckLinkInput, (void**)&deckLinkInput) != S_OK) goto bail;
    if (deckLinkInput->GetDisplayMode(displayMode, &deckLinkDisplayMode) != S_OK) goto bail;
    if (deckLinkDisplayMode->GetName(&displayModeString) == S_OK) {
        modeName = DlToStdString(displayModeString);
        DeleteString(displayModeString);
    }

bail:
    if (deckLinkInput) deckLinkInput->Release();
    if (deckLinkDisplayMode) deckLinkDisplayMode->Release();
    return modeName;
}

std::string escapeJson(const std::string& s) {
    std::string res;
    for (char c : s) {
        if (c == '"') res += "\\\"";
        else if (c == '\\') res += "\\\\";
        else res += c;
    }
    return res;
}

void processDevice(IDeckLink* deckLink, int index, bool isLast) {
    IDeckLinkStatus* deckLinkStatus = NULL;
    dlstring_t       displayName;
    std::string      nameStr = "Unknown";
    HRESULT          res;

    if (deckLink->GetDisplayName(&displayName) == S_OK) {
        nameStr = DlToStdString(displayName);
        DeleteString(displayName);
    }

    std::cout << "  {" << std::endl;
    std::cout << "    \"id\": \"decklink_" << index << "\"," << std::endl;
    std::cout << "    \"device_number\": " << index << "," << std::endl;
    std::cout << "    \"name\": \"" << escapeJson(nameStr) << "\"," << std::endl;

    if (deckLink->QueryInterface(IID_IDeckLinkStatus, (void**)&deckLinkStatus) == S_OK) {
        int64_t intVal;
        bool    boolVal;

        // Temperature
        if (deckLinkStatus->GetInt(bmdDeckLinkStatusDeviceTemperature, &intVal) == S_OK)
            std::cout << "    \"temperature\": " << intVal << "," << std::endl;

        // PCIe Link
        if (deckLinkStatus->GetInt(bmdDeckLinkStatusPCIExpressLinkWidth, &intVal) == S_OK)
            std::cout << "    \"pcie_width\": " << intVal << "," << std::endl;

        // Signal Lock
        bool hasSignal = false;
        if (deckLinkStatus->GetFlag(bmdDeckLinkStatusVideoInputSignalLocked, &boolVal) == S_OK)
            hasSignal = boolVal;

        std::cout << "    \"inputs\": [{" << std::endl;
        std::cout << "      \"id\": \"input_" << index << "\"," << std::endl;
        std::cout << "      \"port\": \"SDI\"," << std::endl;
        std::cout << "      \"signal_detected\": " << (hasSignal ? "true" : "false") << "," << std::endl;

        std::string mode = "No Signal";
        if (hasSignal && deckLinkStatus->GetInt(bmdDeckLinkStatusDetectedVideoInputMode, &intVal) == S_OK) {
            mode = getDisplayModeName(deckLinkStatus, (BMDDisplayMode)intVal);
        }
        std::cout << "      \"format\": \"" << mode << "\"," << std::endl;
        std::cout << "      \"active\": false" << std::endl;
        std::cout << "    }]" << std::endl;

        deckLinkStatus->Release();
    } else {
        std::cout << "    \"inputs\": []" << std::endl;
    }

    std::cout << "  }" << (isLast ? "" : ",") << std::endl;
}

int main(int argc, const char * argv[]) {
    IDeckLinkIterator* deckLinkIterator = NULL;
    IDeckLink*         deckLink = NULL;
    std::vector<IDeckLink*> detectedDevices;

    if (GetDeckLinkIterator(&deckLinkIterator) != S_OK) {
        std::cout << "[]" << std::endl;
        return 1;
    }

    while (deckLinkIterator->Next(&deckLink) == S_OK) {
        detectedDevices.push_back(deckLink);
    }

    std::cout << "[" << std::endl;
    for (size_t i = 0; i < detectedDevices.size(); ++i) {
        processDevice(detectedDevices[i], i, i == detectedDevices.size() - 1);
        detectedDevices[i]->Release();
    }
    std::cout << "]" << std::endl;

    deckLinkIterator->Release();
    return 0;
}
