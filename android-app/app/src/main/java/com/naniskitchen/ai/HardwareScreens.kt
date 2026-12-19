package com.naniskitchen.ai

import android.media.AudioAttributes
import android.media.MediaPlayer
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.Image
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

private val DarkCard = Color(0xFF0F172A)
private val Live = Color(0xFF22C55E)
private val Off = Color(0xFF94A3B8)
private val Warn = Color(0xFFF59E0B)
private val Bad = Color(0xFFDC2626)

private data class ModeUi(val id: String, val title: String, val subtitle: String, val camIcon: ImageVector, val micIcon: ImageVector)

private val MODE_UI = listOf(
    ModeUi(RecordingModes.PHONE, "Phone camera + phone mic", "Simplest. Everything from this phone.", Icons.Rounded.PhoneAndroid, Icons.Rounded.Mic),
    ModeUi(RecordingModes.PHONE_CAM_HW_MIC, "Phone camera + Nani mic", "Phone films, the Nani mic records clear voice. Auto-synced.", Icons.Rounded.PhoneAndroid, Icons.Rounded.SettingsVoice),
    ModeUi(RecordingModes.HW, "Nani camera + Nani mic", "Hands-free: both from the Nani hardware.", Icons.Rounded.Videocam, Icons.Rounded.SettingsVoice),
    ModeUi(RecordingModes.HW_CAM_PHONE_MIC, "Nani camera + phone mic", "Nani camera films, this phone records the sound.", Icons.Rounded.Videocam, Icons.Rounded.Mic)
)

/** Polls the backend for hardware status while [active] is true. */
@Composable
fun rememberHardwareStatus(active: Boolean, intervalMs: Long = 600): State<HardwareStatus> {
    val state = remember { mutableStateOf(HardwareStatus()) }
    LaunchedEffect(active) {
        while (active && isActive) {
            state.value = ApiClient.getHardwareStatus()
            delay(intervalMs)
        }
    }
    return state
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RecordSheet(
    selectedMode: String,
    onSelectMode: (String) -> Unit,
    serverUrl: String,
    onSetServer: (String) -> Unit,
    onStart: (mode: String, dish: String) -> Unit,
    onDismiss: () -> Unit
) {
    val status by rememberHardwareStatus(active = true)
    var dish by remember { mutableStateOf("") }
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val modeInfo = status.modes.firstOrNull { it.id == selectedMode }
    val canStart = selectedMode == RecordingModes.PHONE || modeInfo?.available == true

    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheetState, containerColor = CreamBg) {
        Column(
            Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 18.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Text("Record a cooking video", fontSize = 22.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
            Text("Choose where the picture and the sound come from.", fontSize = 13.sp, color = SlateMuted)

            MODE_UI.forEach { m ->
                val info = status.modes.firstOrNull { it.id == m.id }
                val available = m.id == RecordingModes.PHONE || info?.available == true
                ModeCard(
                    ui = m,
                    selected = selectedMode == m.id,
                    available = available,
                    reason = if (available) "" else (info?.reason?.ifBlank { null } ?: if (status.reachable) "Hardware not connected" else "Checking..."),
                    onClick = { onSelectMode(m.id) }
                )
            }

            if (selectedMode != RecordingModes.PHONE) {
                HardwarePanel(status = status, needMic = RecordingModes.needsNaniMic(selectedMode), needCamera = RecordingModes.needsNaniCamera(selectedMode))
            }

            OutlinedTextField(
                value = dish,
                onValueChange = { dish = it },
                label = { Text("Dish name (optional)") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp)
            )

            Button(
                onClick = { onStart(selectedMode, dish.ifBlank { "Live Kitchen Clip" }) },
                enabled = canStart,
                colors = ButtonDefaults.buttonColors(containerColor = Terracotta),
                shape = RoundedCornerShape(20.dp),
                modifier = Modifier.fillMaxWidth().height(58.dp)
            ) {
                Icon(Icons.Rounded.FiberManualRecord, null)
                Spacer(Modifier.width(8.dp))
                Text(if (canStart) "Start recording" else "Connect the hardware first", fontSize = 17.sp, fontWeight = FontWeight.Bold)
            }

            ServerRow(serverUrl = serverUrl, status = status, onSetServer = onSetServer)
        }
    }
}

@Composable
private fun ModeCard(ui: ModeUi, selected: Boolean, available: Boolean, reason: String, onClick: () -> Unit) {
    val border = if (selected) Terracotta else AmberBorder
    Card(
        onClick = onClick,
        colors = CardDefaults.cardColors(containerColor = if (selected) Color(0xFFFFF1E6) else Color.White),
        border = BorderStroke(if (selected) 2.dp else 1.dp, border),
        shape = RoundedCornerShape(18.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier.size(52.dp).clip(RoundedCornerShape(14.dp)).background(if (selected) Terracotta else Color(0xFFFEF3C7)),
                contentAlignment = Alignment.Center
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(ui.camIcon, null, tint = if (selected) Color.White else Saffron, modifier = Modifier.size(20.dp))
                    Icon(ui.micIcon, null, tint = if (selected) Color.White else Saffron, modifier = Modifier.size(18.dp))
                }
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(ui.title, fontWeight = FontWeight.Bold, fontSize = 15.sp, color = Charcoal)
                Text(ui.subtitle, fontSize = 12.sp, color = SlateMuted)
                Spacer(Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(8.dp).clip(CircleShape).background(if (available) Live else Off))
                    Spacer(Modifier.width(6.dp))
                    Text(if (available) "Ready" else reason, fontSize = 11.sp, fontWeight = FontWeight.SemiBold,
                        color = if (available) Emerald else SlateMuted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            RadioButton(selected = selected, onClick = onClick, colors = RadioButtonDefaults.colors(selectedColor = Terracotta))
        }
    }
}

/** Live hardware status + mic test tools. */
@Composable
fun HardwarePanel(status: HardwareStatus, needMic: Boolean, needCamera: Boolean) {
    val scope = rememberCoroutineScope()
    var gain by remember { mutableIntStateOf(3) }
    var testState by remember { mutableStateOf("idle") }   // idle | starting | recording | processing | done
    var testSessionId by remember { mutableStateOf<String?>(null) }
    var testStartedAt by remember { mutableLongStateOf(0L) }
    var testElapsed by remember { mutableLongStateOf(0L) }
    var testResult by remember { mutableStateOf<MicTestResult?>(null) }
    var testError by remember { mutableStateOf("") }
    var showLogs by remember { mutableStateOf(false) }
    var playing by remember { mutableStateOf(false) }
    val player = remember { mutableStateOf<MediaPlayer?>(null) }
    DisposableEffect(Unit) {
        onDispose {
            player.value?.release()
            // sheet closed while recording -> tell the laptop to drop it, so the mic is never left "busy"
            testSessionId?.let { sid ->
                kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.IO).launch { ApiClient.cancelHardwareSession(sid) }
            }
        }
    }
    LaunchedEffect(testState) {
        while (testState == "recording") { testElapsed = System.currentTimeMillis() - testStartedAt; delay(250) }
    }

    Card(colors = CardDefaults.cardColors(containerColor = DarkCard), shape = RoundedCornerShape(20.dp), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Rounded.Memory, null, tint = Color(0xFFFBBF24))
                Spacer(Modifier.width(8.dp))
                Text("Nani hardware", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 16.sp, modifier = Modifier.weight(1f))
                Text(if (status.transport == "wifi") "via Wi-Fi" else "via laptop (USB)", color = Color(0xFF94A3B8), fontSize = 12.sp)
            }

            // --- status rows
            if (status.transport != "wifi") {
                StatusRow(
                    label = "Laptop hub",
                    ok = status.hubOnline,
                    detail = when {
                        !status.reachable -> "Backend not reachable"
                        status.hubOnline -> "Online"
                        else -> "Offline"
                    },
                    action = if (status.reachable && !status.hubOnline) "Start" else null,
                    onAction = { scope.launch { ApiClient.startHardwareHub() } }
                )
            }
            if (needMic) StatusRow(
                label = "Nani mic",
                ok = status.micReady,
                detail = when {
                    status.micReady && status.micSimulated -> "Simulated (no hardware)"
                    status.micReady -> "Live on ${status.micPort.ifBlank { "Wi-Fi" }}"
                    status.micError.isNotBlank() -> status.micError
                    else -> "Not connected"
                },
                action = if (status.hubOnline && !status.micReady) "Retry" else null,
                onAction = { scope.launch { ApiClient.connectHardwareMic() } }
            )
            if (needCamera) StatusRow(
                label = "Nani camera",
                ok = status.cameraReady,
                detail = when {
                    status.cameraReady -> "Live on ${status.cameraPort.ifBlank { "Wi-Fi" }}  |  ${"%.0f".format(status.cameraFps)} fps  |  ${status.cameraSize}"
                    status.cameraError.isNotBlank() -> status.cameraError
                    else -> "Not connected"
                },
                action = if (status.hubOnline && !status.cameraReady) "Retry" else null,
                onAction = { scope.launch { ApiClient.connectHardwareCamera() } }
            )

            // --- live camera preview + controls
            if (needCamera && status.cameraReady) {
                CameraPreview(active = true, rotation = status.cameraRotation,
                    modifier = Modifier.fillMaxWidth().height(220.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                    // label = what tapping will DO (not the current state)
                    CamButton(if (status.cameraFlash) Icons.Rounded.FlashOff else Icons.Rounded.FlashOn,
                        if (status.cameraFlash) "Turn light off" else "Turn light on", Modifier.weight(1f)) {
                        scope.launch { ApiClient.cameraControl(org.json.JSONObject().put("flash", true)) }
                    }
                    CamButton(Icons.Rounded.Rotate90DegreesCw, "Rotate ${status.cameraRotation}°", Modifier.weight(1f)) {
                        scope.launch { ApiClient.cameraControl(org.json.JSONObject().put("rotation", (status.cameraRotation + 90) % 360)) }
                    }
                }
                Text("Point the camera at the stove. Rotate until the preview is upright - recordings use the same rotation.",
                    color = Color(0xFFCBD5E1), fontSize = 12.sp)
            }

            // --- live level meter (kept visible while a recording is running, so Stop is always reachable)
            if (needMic && (status.micReady || testState == "recording" || testState == "processing")) {
                LevelMeter(levelDbfs = status.micLevelDbfs, peakDbfs = status.micPeakDbfs, clipping = status.micClipping)
                Text(
                    when {
                        status.micClipping -> "Too loud - lower the gain"
                        status.micLevelDbfs < -55 -> "Very quiet - speak near the mic or raise the gain"
                        else -> "Speak or tap a spoon - the bar should move"
                    },
                    color = if (status.micClipping) Color(0xFFFCA5A5) else Color(0xFFCBD5E1), fontSize = 12.sp
                )

                // --- gain + mic check
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Gain", color = Color.White, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    SmallRoundButton(Icons.Rounded.Remove) { if (gain > 0) { gain--; scope.launch { ApiClient.setHardwareMicGain(gain) } } }
                    Text("$gain", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp, modifier = Modifier.width(18.dp))
                    SmallRoundButton(Icons.Rounded.Add) { if (gain < 8) { gain++; scope.launch { ApiClient.setHardwareMicGain(gain) } } }
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = { scope.launch { ApiClient.runHardwareMicCheck(); showLogs = true } }) {
                        Text("Mic check", color = Color(0xFFFBBF24), fontWeight = FontWeight.Bold)
                    }
                }

                // --- Nani mic recording: start / stop, any length, then play it back
                Button(
                    onClick = {
                        when (testState) {
                            "idle", "done" -> {
                                testError = ""; testResult = null
                                player.value?.release(); player.value = null; playing = false
                                testState = "starting"
                                scope.launch {
                                    val start = ApiClient.startMicTest()
                                    if (start.sessionId == null) { testError = start.error ?: "Could not start"; testState = "idle"; return@launch }
                                    testSessionId = start.sessionId
                                    testStartedAt = System.currentTimeMillis(); testElapsed = 0
                                    testState = "recording"
                                }
                            }
                            "recording" -> {
                                val sid = testSessionId ?: return@Button
                                testState = "processing"
                                scope.launch {
                                    val r = ApiClient.stopMicTest(sid)
                                    testSessionId = null
                                    if (r.error.isNotBlank()) { testError = r.error; testState = "idle" } else { testResult = r; testState = "done" }
                                }
                            }
                        }
                    },
                    enabled = testState != "starting" && testState != "processing",
                    colors = ButtonDefaults.buttonColors(containerColor = if (testState == "recording") Bad else Color(0xFF334155)),
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth().height(52.dp)
                ) {
                    Icon(if (testState == "recording") Icons.Rounded.Stop else Icons.Rounded.KeyboardVoice, null)
                    Spacer(Modifier.width(6.dp))
                    val secs = testElapsed / 1000
                    Text(
                        when (testState) {
                            "starting" -> "Starting..."
                            "recording" -> "Stop recording  %02d:%02d".format(secs / 60, secs % 60)
                            "processing" -> "Saving..."
                            "done" -> "Record again with Nani mic"
                            else -> "Record with Nani mic"
                        }, fontWeight = FontWeight.Bold, fontSize = 15.sp
                    )
                }
                if (testState == "recording") {
                    Text("Recording from the Nani mic - talk, cook, take as long as you like. Tap Stop to finish.",
                        color = Color(0xFFFCA5A5), fontSize = 12.sp)
                }
            }
            if (testError.isNotBlank()) Text(testError, color = Color(0xFFFCA5A5), fontSize = 12.sp)
            testResult?.let { r ->
                Row(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Color(0xFF1E293B)).padding(10.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    IconButton(onClick = {
                        player.value?.release(); player.value = null
                        if (playing) { playing = false; return@IconButton }
                        runCatching {
                            val mp = MediaPlayer()
                            mp.setAudioAttributes(AudioAttributes.Builder().setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                            mp.setDataSource(r.audioUrl)
                            mp.setOnPreparedListener { it.start(); playing = true }
                            mp.setOnCompletionListener { playing = false }
                            mp.prepareAsync()
                            player.value = mp
                        }.onFailure { testError = "Playback failed: ${it.message}" }
                    }) {
                        Icon(if (playing) Icons.Rounded.Stop else Icons.Rounded.PlayArrow, null, tint = Live, modifier = Modifier.size(32.dp))
                    }
                    Column(Modifier.weight(1f)) {
                        Text("Nani mic recording - %d:%02d".format(r.durationSec.toInt() / 60, r.durationSec.toInt() % 60), color = Color.White, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                        val verdict = when {
                            r.peakDbfs < -50 -> "Almost silent - check the wiring"
                            r.peakDbfs > -1 -> "Clipping - lower the gain"
                            r.lostPackets > 0 -> "${r.lostPackets} audio packets lost - try a shorter USB cable"
                            else -> "Sounds good"
                        }
                        Text("Peak %.0f dB  |  avg %.0f dB  |  %s".format(r.peakDbfs, r.rmsDbfs, verdict), color = Color(0xFFCBD5E1), fontSize = 11.sp)
                    }
                }
            }

            // --- firmware log lines (diagnostics)
            val logLines = (if (needMic) listOf(status.micInfo) + status.micLogs else emptyList()) +
                (if (needCamera) listOf(status.cameraInfo) + status.cameraLogs else emptyList())
            if (logLines.any { it.isNotBlank() }) {
                Text(if (showLogs) "Hide device log" else "Show device log", color = Color(0xFF93C5FD), fontSize = 12.sp,
                    modifier = Modifier.clickable { showLogs = !showLogs })
                AnimatedVisibility(showLogs) {
                    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(Color.Black).padding(8.dp)) {
                        logLines.filter { it.isNotBlank() }.takeLast(12).forEach {
                            Text(it, color = Color(0xFF86EFAC), fontSize = 10.sp, fontFamily = FontFamily.Monospace)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun StatusRow(label: String, ok: Boolean, detail: String, action: String?, onAction: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
        Box(Modifier.size(10.dp).clip(CircleShape).background(if (ok) Live else Off))
        Spacer(Modifier.width(10.dp))
        Text(label, color = Color.White, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.width(104.dp))
        Text(detail, color = if (ok) Color(0xFF86EFAC) else Color(0xFF94A3B8), fontSize = 12.sp, modifier = Modifier.weight(1f),
            maxLines = 2, overflow = TextOverflow.Ellipsis)
        if (action != null) {
            TextButton(onClick = onAction, contentPadding = PaddingValues(horizontal = 8.dp)) {
                Text(action, color = Color(0xFFFBBF24), fontWeight = FontWeight.Bold, fontSize = 13.sp)
            }
        }
    }
}

@Composable
private fun SmallRoundButton(icon: ImageVector, onClick: () -> Unit) {
    Box(
        Modifier.size(30.dp).clip(CircleShape).background(Color(0xFF334155)).clickable(onClick = onClick),
        contentAlignment = Alignment.Center
    ) { Icon(icon, null, tint = Color.White, modifier = Modifier.size(18.dp)) }
}

@Composable
fun LevelMeter(levelDbfs: Double, peakDbfs: Double, clipping: Boolean) {
    // map -60..0 dBFS -> 0..1
    fun norm(db: Double) = ((db + 60.0) / 60.0).coerceIn(0.0, 1.0).toFloat()
    val level by animateFloatAsState(norm(levelDbfs), tween(120), label = "lvl")
    val peak by animateFloatAsState(norm(peakDbfs), tween(200), label = "pk")
    val barColor = when {
        clipping -> Bad
        level > 0.8f -> Warn
        else -> Live
    }
    Column {
        Box(
            Modifier.fillMaxWidth().height(18.dp).clip(RoundedCornerShape(9.dp)).background(Color(0xFF1E293B))
                .border(1.dp, Color(0xFF334155), RoundedCornerShape(9.dp))
        ) {
            Box(Modifier.fillMaxHeight().fillMaxWidth(level).clip(RoundedCornerShape(9.dp)).background(barColor))
            Box(Modifier.fillMaxHeight().fillMaxWidth(peak), contentAlignment = Alignment.CenterEnd) {
                Box(Modifier.width(3.dp).fillMaxHeight().background(Color.White.copy(alpha = 0.8f)))
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 2.dp), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("quiet", color = Color(0xFF64748B), fontSize = 10.sp)
            Text("%.0f dB".format(levelDbfs.coerceAtLeast(-99.0)), color = Color(0xFFCBD5E1), fontSize = 10.sp, fontWeight = FontWeight.Bold)
            Text("loud", color = Color(0xFF64748B), fontSize = 10.sp)
        }
    }
}

/** Backend address: laptop over USB today; a deployed URL later (saved on the phone). */
@Composable
private fun ServerRow(serverUrl: String, status: HardwareStatus, onSetServer: (String) -> Unit) {
    var editing by remember { mutableStateOf(false) }
    var text by remember(serverUrl) { mutableStateOf(serverUrl) }
    Card(colors = CardDefaults.cardColors(containerColor = Color.White), border = BorderStroke(1.dp, AmberBorder), shape = RoundedCornerShape(16.dp)) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Rounded.Dns, null, tint = Saffron, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Column(Modifier.weight(1f)) {
                    Text("Server", fontWeight = FontWeight.Bold, fontSize = 13.sp, color = Charcoal)
                    Text(
                        (if (serverUrl.isBlank()) "Laptop over USB cable" else serverUrl) + if (status.reachable) "  -  connected" else "  -  not reachable",
                        fontSize = 12.sp, color = if (status.reachable) Emerald else Bad, maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                }
                TextButton(onClick = { editing = !editing }) { Text(if (editing) "Close" else "Change", color = Terracotta, fontWeight = FontWeight.Bold) }
            }
            if (editing) {
                OutlinedTextField(
                    value = text, onValueChange = { text = it }, singleLine = true,
                    label = { Text("Deployed server URL (leave empty for laptop)") },
                    placeholder = { Text("https://your-server.example.com") },
                    modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { onSetServer(text.trim()); editing = false }, colors = ButtonDefaults.buttonColors(containerColor = Charcoal)) { Text("Save") }
                    OutlinedButton(onClick = { text = ""; onSetServer(""); editing = false }) { Text("Use laptop") }
                }
            }
        }
    }
}

/** Full-screen recorder for modes 3 + 4 (Nani camera): live preview, timer, sound level, stop.
 *  phoneLevelDbfs != null means the sound comes from the phone mic (mode 4). */
@Composable
fun HardwareRecordingScreen(startedAtMs: Long, processing: Boolean, onStop: () -> Unit, onCancel: () -> Unit,
                            phoneLevelDbfs: (() -> Double)? = null) {
    val status by rememberHardwareStatus(active = !processing, intervalMs = 400)
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(processing) { while (!processing) { now = System.currentTimeMillis(); delay(250) } }
    val secs = ((now - startedAtMs) / 1000).coerceAtLeast(0)
    Box(Modifier.fillMaxSize().background(DarkCard), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(18.dp), modifier = Modifier.padding(28.dp)) {
            if (processing) {
                CircularProgressIndicator(color = Color(0xFFFBBF24))
                Text("Putting the video and sound together...", color = Color.White, fontSize = 17.sp, fontWeight = FontWeight.Bold)
            } else {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    val blink = (now / 500) % 2 == 0L
                    Box(Modifier.size(14.dp).clip(CircleShape).background(if (blink) Bad else Bad.copy(alpha = 0.3f)))
                    Spacer(Modifier.width(10.dp))
                    Text("REC  %02d:%02d".format(secs / 60, secs % 60), color = Color.White, fontSize = 34.sp, fontWeight = FontWeight.ExtraBold, fontFamily = FontFamily.Monospace)
                }
                CameraPreview(active = !processing, rotation = status.cameraRotation, modifier = Modifier.fillMaxWidth().height(240.dp))
                Text(if (phoneLevelDbfs != null) "Nani camera + phone mic are recording" else "Nani camera + Nani mic are recording",
                    color = Color(0xFFCBD5E1), fontSize = 15.sp)
                if (phoneLevelDbfs != null) {
                    val lvl = phoneLevelDbfs()
                    Box(Modifier.fillMaxWidth()) { LevelMeter(lvl, lvl, lvl > -1.0) }
                } else {
                    Box(Modifier.fillMaxWidth()) { LevelMeter(status.micLevelDbfs, status.micPeakDbfs, status.micClipping) }
                }
                if (!status.cameraReady && status.reachable) Text("Camera signal lost!", color = Color(0xFFFCA5A5), fontWeight = FontWeight.Bold)
                if (phoneLevelDbfs == null && !status.micReady && status.reachable) Text("Mic signal lost!", color = Color(0xFFFCA5A5), fontWeight = FontWeight.Bold)
                Button(
                    onClick = onStop,
                    colors = ButtonDefaults.buttonColors(containerColor = Bad),
                    shape = CircleShape,
                    modifier = Modifier.size(96.dp)
                ) { Icon(Icons.Rounded.Stop, null, modifier = Modifier.size(44.dp)) }
                TextButton(onClick = onCancel) { Text("Discard", color = Color(0xFF94A3B8)) }
            }
        }
    }
}


@Composable
private fun CamButton(icon: ImageVector, label: String, modifier: Modifier, onClick: () -> Unit) {
    Button(onClick = onClick, colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF334155)),
        shape = RoundedCornerShape(12.dp), modifier = modifier, contentPadding = PaddingValues(horizontal = 8.dp, vertical = 6.dp)) {
        Icon(icon, null, tint = Color(0xFFFBBF24), modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(6.dp))
        Text(label, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Color.White)
    }
}

/** Live view of the Nani camera (polls the latest frame ~6 times a second). */
@Composable
fun CameraPreview(active: Boolean, rotation: Int, modifier: Modifier = Modifier) {
    var bmp by remember { mutableStateOf<androidx.compose.ui.graphics.ImageBitmap?>(null) }
    LaunchedEffect(active) {
        while (active && isActive) {
            val bytes = ApiClient.getCameraSnapshot()
            if (bytes != null) {
                val decoded = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Default) {
                    android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                }
                if (decoded != null) bmp = decoded.asImageBitmap()
            }
            delay(160)
        }
    }
    Box(modifier.clip(RoundedCornerShape(16.dp)).background(Color.Black), contentAlignment = Alignment.Center) {
        val b = bmp
        if (b == null) {
            Text("Waiting for the camera picture...", color = Color(0xFF94A3B8), fontSize = 13.sp)
        } else {
            val sideways = rotation % 180 == 90
            Image(
                bitmap = b, contentDescription = "Nani camera live view", contentScale = ContentScale.Fit,
                modifier = Modifier.fillMaxSize().graphicsLayer {
                    rotationZ = rotation.toFloat()
                    if (sideways) { val k = b.height.toFloat() / b.width.toFloat(); scaleX = k; scaleY = k }
                }
            )
        }
        Row(Modifier.align(Alignment.TopStart).padding(8.dp).clip(RoundedCornerShape(8.dp)).background(Color.Black.copy(alpha = 0.55f))
            .padding(horizontal = 8.dp, vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(7.dp).clip(CircleShape).background(if (b != null) Live else Off))
            Spacer(Modifier.width(5.dp))
            Text("LIVE", color = Color.White, fontSize = 10.sp, fontWeight = FontWeight.Bold)
        }
    }
}
