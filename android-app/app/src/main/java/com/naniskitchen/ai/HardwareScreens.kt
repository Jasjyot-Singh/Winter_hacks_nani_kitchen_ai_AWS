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
