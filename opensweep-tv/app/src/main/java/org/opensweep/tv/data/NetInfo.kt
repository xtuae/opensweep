package org.opensweep.tv.data

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiInfo
import android.net.wifi.WifiManager
import android.os.Build
import java.net.Inet4Address

data class ConnectionInfo(
    /** "Wi-Fi", "Ethernet", "Offline", ... */
    val transport: String,
    val rssiDbm: Int?,
    val frequencyMhz: Int?,
    val linkSpeedMbps: Int?,
    /** DNS servers the TV currently uses (often your router). */
    val dnsServers: List<String>,
)

/** Local-only: reads the current connection from the OS. Makes no network requests. */
object NetInfo {
    fun read(context: Context): ConnectionInfo {
        val cm = context.getSystemService(ConnectivityManager::class.java)
        val network = cm.activeNetwork
        val caps = network?.let { cm.getNetworkCapabilities(it) }
        val dns = network?.let { cm.getLinkProperties(it) }?.dnsServers
            ?.filterIsInstance<Inet4Address>()   // the benchmark speaks IPv4 UDP
            ?.mapNotNull { it.hostAddress }
            .orEmpty()

        val transport = when {
            caps == null -> "Offline"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "Ethernet"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "Wi-Fi"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "Mobile data"
            else -> "Other"
        }
        if (transport != "Wi-Fi") return ConnectionInfo(transport, null, null, null, dns)

        val wifi: WifiInfo? = if (Build.VERSION.SDK_INT >= 31) {
            caps?.transportInfo as? WifiInfo
        } else {
            @Suppress("DEPRECATION")
            context.applicationContext.getSystemService(WifiManager::class.java)?.connectionInfo
        }
        return ConnectionInfo(
            transport = transport,
            rssiDbm = wifi?.rssi?.takeIf { it in -127..0 && it != -127 },
            frequencyMhz = wifi?.frequency?.takeIf { it > 0 },
            linkSpeedMbps = wifi?.linkSpeed?.takeIf { it > 0 },
            dnsServers = dns,
        )
    }
}
