#include "NodeIdentity.h"

#include <ESP8266WiFi.h>

extern "C" {
#include <user_interface.h>
}

bool NodeIdentity::begin()
{
    WiFi.mode(WIFI_STA);
    chipId_ = ESP.getChipId();
    return wifi_get_macaddr(STATION_IF, mac_);
}
