package org.opensweep.tv.net

/** Wi-Fi band from the channel's centre frequency in MHz. */
fun wifiBand(frequencyMhz: Int): String = when (frequencyMhz) {
    in 2400..2500 -> "2.4 GHz"
    in 4900..5899 -> "5 GHz"
    in 5925..7125 -> "6 GHz"
    in 57000..71000 -> "60 GHz"
    else -> "Unknown band"
}

/** Rough signal quality from RSSI in dBm (typical consumer-router thresholds). */
fun signalQuality(rssiDbm: Int): String = when {
    rssiDbm >= -55 -> "Excellent"
    rssiDbm >= -67 -> "Good"
    rssiDbm >= -75 -> "Fair"
    rssiDbm >= -85 -> "Weak"
    else -> "Very weak"
}

/** 0–100 for drawing a bar; -100 dBm maps to 0, -50 dBm or better to 100. */
fun signalPercent(rssiDbm: Int): Int = ((rssiDbm + 100) * 2).coerceIn(0, 100)

fun wifiTips(frequencyMhz: Int, rssiDbm: Int): List<String> {
    val tips = ArrayList<String>()
    val band = wifiBand(frequencyMhz)
    if (band == "2.4 GHz") {
        tips += "You're on 2.4 GHz. If your router also offers 5 GHz, connect the TV to it: it's usually much faster at short range."
    }
    if (rssiDbm < -67) {
        tips += "Signal is ${signalQuality(rssiDbm).lowercase()}. Move the router closer or higher, or use a mesh node or Ethernet cable for 4K."
    }
    if (tips.isEmpty()) tips += "Wi-Fi looks healthy. For the most stable 4K streaming, Ethernet is still best."
    return tips
}
