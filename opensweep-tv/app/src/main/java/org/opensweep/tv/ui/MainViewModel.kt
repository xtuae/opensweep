package org.opensweep.tv.ui

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.opensweep.tv.data.AppInfo
import org.opensweep.tv.data.AppRepository
import org.opensweep.tv.data.ConnectionInfo
import org.opensweep.tv.data.DeviceStorage
import org.opensweep.tv.data.LargeFile
import org.opensweep.tv.data.LargeFileScanner
import org.opensweep.tv.data.NetInfo
import org.opensweep.tv.data.SystemAccess
import org.opensweep.tv.net.DnsBenchmark
import org.opensweep.tv.net.DnsServerResult
import org.opensweep.tv.net.LatencyStats
import org.opensweep.tv.net.PUBLIC_DNS_PROVIDERS
import org.opensweep.tv.net.SpeedTester
import org.opensweep.tv.net.UdpDnsTransport
import org.opensweep.tv.net.dnsTips

class MainViewModel(app: Application) : AndroidViewModel(app) {
    private val ctx get() = getApplication<Application>()
    private val repo = AppRepository(app)
    private val scanner = LargeFileScanner(app)

    // Permissions
    var hasUsageAccess by mutableStateOf(false); private set
    var hasMediaAccess by mutableStateOf(false); private set
    var hasAllFilesAccess by mutableStateOf(false); private set

    // Storage + apps
    var storage by mutableStateOf<DeviceStorage?>(null); private set
    var apps by mutableStateOf<List<AppInfo>>(emptyList()); private set
    var appsLoading by mutableStateOf(false); private set
    var ownCacheBytes by mutableStateOf(0L); private set
    var status by mutableStateOf<String?>(null)

    // Large files
    var largeFiles by mutableStateOf<List<LargeFile>>(emptyList()); private set
    var largeScanning by mutableStateOf(false); private set
    var largeScanned by mutableStateOf(false); private set

    // Network
    var connection by mutableStateOf<ConnectionInfo?>(null); private set
    var speedPhase by mutableStateOf<String?>(null); private set
    var downloadMbps by mutableStateOf<Double?>(null); private set
    var uploadMbps by mutableStateOf<Double?>(null); private set
    var latency by mutableStateOf<LatencyStats?>(null); private set
    var speedError by mutableStateOf<String?>(null); private set
    var dnsResults by mutableStateOf<List<DnsServerResult>>(emptyList()); private set
    var dnsProgress by mutableStateOf<Float?>(null); private set
    var dnsTipsList by mutableStateOf<List<String>>(emptyList()); private set

    private var speedJob: Job? = null
    private var dnsJob: Job? = null

    /** Called on start and every time the user comes back from a system screen. */
    fun onResume() {
        val hadUsage = hasUsageAccess
        hasUsageAccess = SystemAccess.hasUsageAccess(ctx)
        hasMediaAccess = SystemAccess.hasMediaAccess(ctx)
        hasAllFilesAccess = SystemAccess.hasAllFilesAccess(ctx)
        connection = NetInfo.read(ctx)
        // Reload: the user may have just cleared a cache, uninstalled an app or granted access.
        loadApps(quiet = apps.isNotEmpty() && hadUsage == hasUsageAccess)
    }

    fun loadApps(quiet: Boolean = false) {
        if (appsLoading) return
        appsLoading = !quiet
        viewModelScope.launch {
            val (s, list, own) = withContext(Dispatchers.IO) {
                Triple(repo.deviceStorage(), repo.installedApps(), repo.ownCacheBytes())
            }
            storage = s
            apps = list
            ownCacheBytes = own
            appsLoading = false
        }
    }

    fun uninstallCandidates(): List<AppInfo> = apps
        .filter { repo.isUninstallable(it) }
        .sortedWith(compareBy<AppInfo> { it.lastUsedMs ?: Long.MAX_VALUE }.thenBy { it.installedMs })

    fun clearOwnCache() {
        viewModelScope.launch {
            val freed = withContext(Dispatchers.IO) { repo.clearOwnCache() }
            ownCacheBytes = withContext(Dispatchers.IO) { repo.ownCacheBytes() }
            status = "Cleared ${formatBytes(freed)} from OpenSweep's own cache."
        }
    }

    fun scanLargeFiles() {
        if (largeScanning) return
        largeScanning = true
        viewModelScope.launch {
            largeFiles = try {
                withContext(Dispatchers.IO) { scanner.scan() }
            } catch (e: Exception) {
                status = "Scan failed: ${e.message}"
                emptyList()
            }
            largeScanning = false
            largeScanned = true
        }
    }

    fun deleteDirect(file: LargeFile) {
        viewModelScope.launch {
            val ok = withContext(Dispatchers.IO) {
                if (file.mediaUri == null) scanner.deleteFile(file) else scanner.deleteMediaLegacy(file)
            }
            if (ok) {
                largeFiles = largeFiles - file
                status = "Deleted ${file.name} (${formatBytes(file.sizeBytes)})."
            } else {
                status = "Couldn't delete ${file.name}. Android may not allow it without All files access."
            }
        }
    }

    /** After the system's MediaStore delete dialog returns OK. */
    fun onMediaDeleted(file: LargeFile) {
        largeFiles = largeFiles - file
        status = "Deleted ${file.name} (${formatBytes(file.sizeBytes)})."
    }

    fun runSpeedTest() {
        if (speedJob?.isActive == true) return
        downloadMbps = null; uploadMbps = null; latency = null; speedError = null
        speedJob = viewModelScope.launch {
            val tester = SpeedTester()
            try {
                speedPhase = "Measuring latency…"
                latency = LatencyStats.from(tester.latency())
                if (latency == null) error("Couldn't reach speed.cloudflare.com. Is the TV online?")
                speedPhase = "Testing download…"
                downloadMbps = tester.download { downloadMbps = it }.mbps
                speedPhase = "Testing upload…"
                uploadMbps = tester.upload { uploadMbps = it }.mbps
                speedPhase = null
            } catch (e: Exception) {
                speedError = e.message ?: e.javaClass.simpleName
                speedPhase = null
            }
            connection = NetInfo.read(ctx)
        }
    }

    fun runDnsBenchmark() {
        if (dnsJob?.isActive == true) return
        dnsResults = emptyList(); dnsTipsList = emptyList()
        dnsProgress = 0f
        dnsJob = viewModelScope.launch {
            val publicIps = PUBLIC_DNS_PROVIDERS.map { it.ip }.toSet()
            val current = NetInfo.read(ctx).dnsServers.firstOrNull()
            val targets = buildList {
                if (current != null && current !in publicIps) add(DnsBenchmark.Target("Your current DNS", current, isCurrent = true))
                PUBLIC_DNS_PROVIDERS.forEach {
                    add(DnsBenchmark.Target(it.name, it.ip, isCurrent = it.ip == current))
                }
            }
            val results = DnsBenchmark(UdpDnsTransport()).run(targets) { done, total ->
                dnsProgress = done.toFloat() / total
            }
            dnsResults = results
            dnsTipsList = dnsTips(results)
            dnsProgress = null
        }
    }
}
