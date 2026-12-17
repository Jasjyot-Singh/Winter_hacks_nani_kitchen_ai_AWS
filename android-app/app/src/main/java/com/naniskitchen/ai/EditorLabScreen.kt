package com.naniskitchen.ai

import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.widget.MediaController
import android.widget.VideoView
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.slideInVertically
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private val thumbCache = mutableMapOf<String, Bitmap?>()

@OptIn(ExperimentalFoundationApi::class)
/**
 * Editor state that must outlive the Create screen: switching tabs while a render is running used to destroy the screen
 * (and cancel the render coroutine). The session lives in the app root, the render runs on the app-level scope.
 */
class EditorSession {
    var selectedIds by mutableStateOf<List<String>>(emptyList())
    var customCaptions by mutableStateOf<Map<String, String>>(emptyMap())
    var config by mutableStateOf(EditorConfig())
    var chatHistory by mutableStateOf(
        listOf(ChatMsg(false, "Namaste Nani! Speak or type how you want your video edited - e.g. \"Fast festive reel with neon captions\" or \"Calm vintage look with sitar music\"."))
    )
    var isEditing by mutableStateOf(false)
    var isChatBusy by mutableStateOf(false)
    var editError by mutableStateOf<String?>(null)
    var editedResult by mutableStateOf<EditorResult?>(null)
    var previewUrl by mutableStateOf<String?>(null)
}

@Composable
fun EditorLabScreen(
    session: EditorSession,
    appScope: kotlinx.coroutines.CoroutineScope,
    clips: List<EditorClip>,
    onUploadGallery: () -> Unit,
    onRecordLive: () -> Unit,
    onRunAiEdit: suspend (List<String>, EditorConfig, List<String>) -> EditorResult?,
    onRunAiCommand: suspend (String, List<String>, EditorConfig, List<String>) -> EditorAiCommandResult?,
    onStartVoice: ((String) -> Unit) -> Unit,
    onSpeakReply: (String) -> Unit
) {
    val scope = rememberCoroutineScope()
    val haptic = LocalHapticFeedback.current

    var selectedIds by session::selectedIds
    var customCaptions by session::customCaptions
    var config by session::config

    var showCustomize by remember { mutableStateOf(false) }
    var showTextInputs by remember { mutableStateOf(false) }
    var chatExpanded by remember { mutableStateOf(false) }
    var chatInput by remember { mutableStateOf("") }
    var chatHistory by session::chatHistory

    var isEditing by session::isEditing
    var isChatBusy by session::isChatBusy
    var editError by session::editError
    var editedResult by session::editedResult
    var previewUrl by session::previewUrl

    LaunchedEffect(Unit) {
        val saved = ApiClient.getEditorChatHistory()
        if (saved.isNotEmpty() && !session.isChatBusy) chatHistory = saved
    }

    val activeVideoUrl = editedResult?.editedVideoUrl ?: previewUrl
    val selectionMode = selectedIds.isNotEmpty()

    BackHandler(enabled = showCustomize || chatExpanded || selectionMode) {
        when {
            showCustomize -> showCustomize = false
            chatExpanded -> chatExpanded = false
            selectionMode -> selectedIds = emptyList()
        }
    }

    fun executeChatCommand(rawCmd: String) {
        val cmd = rawCmd.trim()
        if (cmd.isEmpty() || isEditing || isChatBusy) return
        chatInput = ""
        chatExpanded = true
        chatHistory = chatHistory + ChatMsg(true, cmd)
        appScope.launch {
            isChatBusy = true
            editError = null
            val orderedCaps = selectedIds.map { customCaptions[it] ?: "" }
            val res = onRunAiCommand(cmd, selectedIds, config, orderedCaps)
            if (res != null) {
                config = res.appliedConfig
                if (res.selectedClipIds.isNotEmpty()) {
                    selectedIds = res.selectedClipIds
                }
                if (res.editedResult != null) {
                    editedResult = res.editedResult
                }
                chatHistory = chatHistory + ChatMsg(false, res.reply)
                onSpeakReply(res.reply)
            } else {
                val detail = ApiClient.lastError?.takeIf { it.isNotBlank() }?.let { " ($it)" } ?: ""
                val err = "Could not reach AI Video Editor$detail"
                editError = err
                chatHistory = chatHistory + ChatMsg(false, err)
            }
            isChatBusy = false
        }
    }

    Box(Modifier.fillMaxSize().background(CreamBg)) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            // 1. TOP RESERVED AREA FOR FINAL EDITED REEL
            Card(
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                shape = RoundedCornerShape(24.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(12.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Row(
                        Modifier.fillMaxWidth().padding(bottom = 8.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            Icon(Icons.Rounded.Movie, null, tint = Color(0xFFFBBF24), modifier = Modifier.size(18.dp))
                            Text(
                                if (editedResult != null) "Final AI-Edited Reel"
                                else if (previewUrl != null) "Clip Preview"
                                else "Final Edited Reel",
                                color = Color.White,
                                fontWeight = FontWeight.Bold,
                                fontSize = 15.sp
                            )
                        }
                        if (editedResult != null) {
                            Text(
                                "${editedResult!!.clipCount} clips merged",
                                color = Color(0xFF34D399),
                                fontWeight = FontWeight.Bold,
                                fontSize = 13.sp
                            )
                        }
                    }

                    if (!editedResult?.styleApplied.isNullOrBlank()) {
                        Text(
                            editedResult!!.styleApplied,
                            color = Color(0xFFFDE68A),
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.padding(bottom = 8.dp)
                        )
                    }

                    if (isEditing) {
                        Box(Modifier.fillMaxWidth().height(235.dp), contentAlignment = Alignment.Center) {
                            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                CircularProgressIndicator(color = Terracotta)
                                Text("AI editing clips, captions & music...", color = Color.White, fontWeight = FontWeight.SemiBold)
                            }
                        }
                    } else if (activeVideoUrl != null) {
                        val fmtActive = editedResult?.format ?: config.format
                        val boxMod = when (fmtActive) {
                            "VERTICAL_9_16" -> Modifier.width(185.dp).aspectRatio(9f / 16f).clip(RoundedCornerShape(16.dp))
                            "SQUARE_1_1" -> Modifier.width(240.dp).aspectRatio(1f).clip(RoundedCornerShape(16.dp))
                            else -> Modifier.fillMaxWidth().aspectRatio(16f / 9f).clip(RoundedCornerShape(16.dp))
                        }
                        Box(boxMod.background(Color.Black)) {
                            AndroidView(
                                factory = { ctx ->
                                    VideoView(ctx).apply {
                                        val mc = MediaController(ctx)
                                        mc.setAnchorView(this)
                                        setMediaController(mc)
                                        setOnPreparedListener { mp -> mp.isLooping = true; start() }
                                    }
                                },
                                update = { view ->
                                    if (view.tag != activeVideoUrl) {
                                        view.tag = activeVideoUrl
                                        view.setVideoURI(Uri.parse(activeVideoUrl))
                                        view.start()
                                    }
                                },
                                modifier = Modifier.fillMaxSize()
                            )
                        }
                    } else {
                        Box(
                            Modifier
                                .fillMaxWidth()
                                .height(200.dp)
                                .clip(RoundedCornerShape(16.dp))
                                .background(Color(0xFF1E293B)),
                            contentAlignment = Alignment.Center
                        ) {
                            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                Icon(Icons.Rounded.AutoAwesome, null, tint = Color(0xFFFBBF24), modifier = Modifier.size(40.dp))
                                Text("Your Final Edited Reel Plays Here", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 16.sp)
                                Text("Long-press clips OR ask the AI Editor below", color = Color(0xFFCBD5E1), fontSize = 13.sp)
                            }
                        }
                    }

                    if (editedResult?.segments?.isNotEmpty() == true) {
                        Spacer(Modifier.height(10.dp))
                        Column(
                            Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Color(0xFF1E293B)).padding(10.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                Text(
                                    "AI Studio Plan (${editedResult!!.plannerSource.ifBlank { "Auto" }})",
                                    color = Color(0xFFFBBF24),
                                    fontSize = 11.sp,
                                    fontWeight = FontWeight.ExtraBold
                                )
                                if (editedResult!!.qaPassed == true) {
                                    val durTag = editedResult!!.totalDurationSec?.let { "${it}s • " } ?: ""
                                    Text("${durTag}QA Passed ✓", color = Color(0xFF34D399), fontSize = 11.sp, fontWeight = FontWeight.Bold)
                                }
                            }
                            if (editedResult!!.durationReason.isNotBlank()) {
                                Text(
                                    editedResult!!.durationReason,
                                    color = Color(0xFFCBD5E1),
                                    fontSize = 11.sp
                                )
                            }
                            if (editedResult!!.storyCoherenceScore != null) {
                                val badge = if (editedResult!!.storyVerified == true) "Story Verified ✓" else "Story Draft"
                                val visPart = editedResult!!.storyVisualScore?.let { " • Visual $it/10" } ?: ""
                                Text(
                                    "$badge • Coherence ${editedResult!!.storyCoherenceScore}/10 • Clarity ${editedResult!!.storyClarityScore}/10$visPart" +
                                        (if (editedResult!!.storyLogLine.isNotBlank()) " — ${editedResult!!.storyLogLine}" else ""),
                                    color = Color(0xFF6EE7B7),
                                    fontSize = 11.sp,
                                    fontWeight = FontWeight.SemiBold
                                )
                            }
                            if (editedResult!!.transcriptSummary.isNotBlank()) {
                                Text(
                                    editedResult!!.transcriptSummary,
                                    color = Color(0xFF93C5FD),
                                    fontSize = 11.sp
                                )
                            }
                            editedResult!!.segments.forEachIndexed { i, seg ->
                                val rolePrefix = if (seg.role.isNotBlank()) "[${seg.role}] " else ""
                                Text(
                                    "#${i + 1} $rolePrefix${seg.caption} (${seg.startSec}s–${seg.endSec}s)",
                                    color = Color(0xFFE2E8F0),
                                    fontSize = 12.sp
                                )
                            }
                        }
                    }
                }
            }

            // 2. ADD NEW VIDEO (GALLERY OR RECORD)
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                OutlinedButton(
                    onClick = onUploadGallery,
                    shape = RoundedCornerShape(16.dp),
                    border = BorderStroke(1.5.dp, AmberBorder),
                    colors = ButtonDefaults.outlinedButtonColors(containerColor = Color.White),
                    modifier = Modifier.weight(1f).height(50.dp)
                ) {
                    Icon(Icons.Rounded.PhotoLibrary, null, tint = Terracotta)
                    Spacer(Modifier.width(6.dp))
                    Text("Gallery", fontWeight = FontWeight.Bold, color = Charcoal)
                }
                Button(
                    onClick = onRecordLive,
                    shape = RoundedCornerShape(16.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = Charcoal),
                    modifier = Modifier.weight(1f).height(50.dp)
                ) {
                    Icon(Icons.Rounded.Videocam, null, tint = Color(0xFFFBBF24))
                    Spacer(Modifier.width(6.dp))
                    Text("Record", fontWeight = FontWeight.Bold, color = Color.White)
                }
            }

            // 3. ALL CLIPS HEADER
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Column {
                    Text("All Clips (${clips.size})", fontSize = 20.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
                    Text(
                        if (selectionMode) "Tap clips to add/remove • ${selectedIds.size} selected"
                        else "Long-press a clip to select multiple • Tap to preview",
                        fontSize = 13.sp,
                        color = if (selectionMode) Terracotta else SlateMuted,
                        fontWeight = if (selectionMode) FontWeight.Bold else FontWeight.Normal
                    )
                }
                if (selectionMode) {
                    TextButton(onClick = { selectedIds = emptyList(); showCustomize = false }) {
                        Text("Clear", color = Terracotta, fontWeight = FontWeight.Bold)
                    }
                }
            }

            // 4. 2-COLUMN VISUAL CLIPS GRID
            val rows = clips.chunked(2)
            rows.forEach { rowClips ->
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                    rowClips.forEach { clip ->
                        val orderIdx = selectedIds.indexOf(clip.clipId)
                        val isSelected = orderIdx >= 0
                        ClipGridCard(
                            clip = clip,
                            isSelected = isSelected,
                            orderNumber = orderIdx + 1,
                            modifier = Modifier.weight(1f),
                            onTap = {
                                if (selectionMode) {
                                    selectedIds = if (isSelected) selectedIds - clip.clipId else selectedIds + clip.clipId
                                } else {
                                    editedResult = null
                                    previewUrl = clip.videoUrl
                                }
                            },
                            onLongPress = {
                                haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                if (!isSelected) {
                                    selectedIds = selectedIds + clip.clipId
                                }
                            }
                        )
                    }
                    if (rowClips.size == 1) Spacer(Modifier.weight(1f))
                }
            }

            Spacer(Modifier.height(250.dp))
        }

        // 5. BOTTOM DOCKED EDITOR CONTROLS + VOICE AI VIDEO CHATBOT
        Card(
            colors = CardDefaults.cardColors(containerColor = Color.White),
            shape = RoundedCornerShape(topStart = 24.dp, topEnd = 24.dp),
            elevation = CardDefaults.cardElevation(defaultElevation = 12.dp),
            border = BorderStroke(1.dp, AmberBorder),
            modifier = Modifier.align(Alignment.BottomCenter).fillMaxWidth()
        ) {
            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (editError != null) {
                    Text(editError!!, color = Color(0xFFDC2626), fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }

                // A. SELECTION CUSTOMIZE & MANUAL EDIT ROW
                AnimatedVisibility(visible = selectionMode, enter = slideInVertically { it } + fadeIn()) {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                            OutlinedButton(
                                onClick = { showCustomize = !showCustomize; if (showCustomize) chatExpanded = false },
                                shape = RoundedCornerShape(14.dp),
                                border = BorderStroke(1.5.dp, if (showCustomize) Terracotta else AmberBorder),
                                colors = ButtonDefaults.outlinedButtonColors(
                                    containerColor = if (showCustomize) Color(0xFFFFF7ED) else Color.White
                                ),
                                modifier = Modifier.height(46.dp)
                            ) {
                                Icon(Icons.Rounded.Tune, null, tint = Terracotta, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Customize", color = Charcoal, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                            }

                            Button(
                                enabled = !isEditing,
                                onClick = {
                                    appScope.launch {
                                        isEditing = true
                                        editError = null
                                        val orderedCaps = selectedIds.map { customCaptions[it] ?: "" }
                                        val res = onRunAiEdit(selectedIds, config, orderedCaps)
                                        if (res != null) {
                                            editedResult = res
                                            showCustomize = false
                                        } else {
                                            val detail = ApiClient.lastError?.takeIf { it.isNotBlank() }?.let { " ($it)" } ?: ""
                                            editError = "Could not generate video$detail"
                                        }
                                        isEditing = false
                                    }
                                },
                                colors = ButtonDefaults.buttonColors(containerColor = Terracotta),
                                shape = RoundedCornerShape(14.dp),
                                modifier = Modifier.weight(1f).height(46.dp)
                            ) {
                                Icon(Icons.Rounded.AutoAwesome, null, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(6.dp))
                                Text(
                                    if (isEditing) "Generating..." else "Edit (${selectedIds.size})",
                                    fontSize = 15.sp,
                                    fontWeight = FontWeight.ExtraBold
                                )
                            }
                        }

                        // SIMPLIFIED EXPANDABLE CUSTOMIZE PANEL (ALL RICH VIDEO CONTROLS)
                        AnimatedVisibility(visible = showCustomize) {
                            Column(
                                Modifier
                                    .fillMaxWidth()
                                    .heightIn(max = 260.dp)
                                    .clip(RoundedCornerShape(16.dp))
                                    .background(Color(0xFFFFFBEB))
                                    .verticalScroll(rememberScrollState())
                                    .padding(12.dp),
                                verticalArrangement = Arrangement.spacedBy(10.dp)
                            ) {
                                OptionGroup(
                                    "0. Studio Preset",
                                    listOf(
                                        "energetic" to "Energetic Reels",
                                        "cozy_vlog" to "Cozy Vlog",
                                        "cinematic" to "Cinematic Film",
                                        "aesthetic" to "Aesthetic",
                                        "documentary" to "Documentary",
                                        "traditional" to "Traditional"
                                    ),
                                    config.stylePreset
                                ) { preset ->
                                    config = when (preset) {
                                        "energetic" -> config.copy(stylePreset = preset, captionStyle = "neon_pop", musicTrack = "upbeat_festive", colorLook = "vibrant_pop", speed = 1.15, clipDuration = 2.2)
                                        "cinematic" -> config.copy(stylePreset = preset, captionStyle = "classic_white", musicTrack = "calm_lofi", colorLook = "cinematic", transition = "dissolve", speed = 0.95, clipDuration = 3.5)
                                        "aesthetic" -> config.copy(stylePreset = preset, captionStyle = "clean_pill", musicTrack = "calm_lofi", colorLook = "crisp_bright", transition = "fade", speed = 1.0, clipDuration = 3.0)
                                        "documentary" -> config.copy(stylePreset = preset, captionStyle = "classic_white", musicTrack = "traditional_sitar", colorLook = "vintage_film", transition = "dissolve", speed = 0.92, clipDuration = 3.8)
                                        "traditional" -> config.copy(stylePreset = preset, captionStyle = "terracotta_bold", musicTrack = "traditional_sitar", colorLook = "warm_golden", transition = "slideup", speed = 1.0, clipDuration = 3.0)
                                        else -> config.copy(stylePreset = preset, captionStyle = "karaoke_gold", musicTrack = "warm_acoustic", colorLook = "warm_golden", transition = "smoothleft", speed = 1.0, clipDuration = 3.0)
                                    }
                                }
                                OptionGroup("1. Format", listOf("VERTICAL_9_16" to "9:16 Reels", "SQUARE_1_1" to "1:1 Square", "HORIZONTAL_16_9" to "16:9 YouTube"), config.format) {
                                    config = config.copy(format = it)
                                }
                                OptionGroup(
                                    "2. Music Track",
                                    listOf(
                                        "auto" to "✨ AI Auto",
                                        "jolly" to "Jolly & Happy",
                                        "piano_calm" to "Calm Piano",
                                        "sad_emotional" to "Emotional / Nostalgic Piano",
                                        "warm_acoustic" to "Warm Acoustic",
                                        "upbeat_festive" to "Upbeat Festive",
                                        "calm_lofi" to "Calm Lo-Fi",
                                        "cinematic" to "Cinematic Swell",
                                        "traditional_sitar" to "Traditional Indian",
                                        "christmas_bells" to "Winter / Christmas Bells",
                                        "none" to "No Music (Voice Only)"
                                    ),
                                    config.musicTrack
                                ) { config = config.copy(musicTrack = it) }

                                OptionGroup(
                                    "3. Caption Style",
                                    listOf(
                                        "auto" to "✨ AI Auto",
                                        "karaoke_gold" to "Karaoke Gold",
                                        "clean_pill" to "Clean Pill",
                                        "neon_pop" to "Neon Pop",
                                        "classic_white" to "Classic White",
                                        "terracotta_bold" to "Terracotta Bold",
                                        "minimal_clean" to "Minimal Clean",
                                        "bold_outline" to "Bold Outline",
                                        "highlight_box" to "Highlight Box",
                                        "elegant_serif" to "Elegant Serif",
                                        "handwritten_warm" to "Handwritten Warm",
                                        "festive_gold" to "Festive Gold",
                                        "glass_frost" to "Frosted Glass",
                                        "paper_label" to "Paper Label",
                                        "cinema_subtitle" to "Cinema Subtitle",
                                        "bubbly_fun" to "Bubbly Fun",
                                        "desi_warm" to "Desi Warm",
                                        "headline_impact" to "Headline Impact"
                                    ),
                                    config.captionStyle
                                ) { config = config.copy(captionStyle = it, addCaptions = true) }

                                OptionGroup(
                                    "3b. Caption Animation",
                                    listOf(
                                        "auto" to "✨ AI Auto",
                                        "karaoke_pop" to "Karaoke Pop",
                                        "word_pop" to "Word Pop",
                                        "highlight_sweep" to "Highlight Sweep",
                                        "fade_soft" to "Soft Fade",
                                        "rise_mask" to "Rise Up",
                                        "blur_in" to "Blur In",
                                        "bounce_up" to "Bounce Up",
                                        "slide_in" to "Slide In",
                                        "zoom_punch" to "Zoom Punch",
                                        "typewriter" to "Typewriter",
                                        "glow_pulse" to "Glow Pulse",
                                        "word_flash" to "Word Flash"
                                    ),
                                    config.captionAnimation
                                ) { config = config.copy(captionAnimation = it, addCaptions = true) }

                                ColorSwatchRow("Text Color", config.captionColor) {
                                    config = config.copy(captionColor = it, addCaptions = true)
                                }
                                ColorSwatchRow("Highlight Color", config.captionHighlightColor) {
                                    config = config.copy(captionHighlightColor = it, addCaptions = true)
                                }
                                ColorSwatchRow("Backdrop Pill", config.captionBgColor, includeNone = true) {
                                    config = config.copy(captionBgColor = it, addCaptions = true)
                                }
                                OptionGroup(
                                    "Caption Size & Position",
                                    listOf("small" to "Small", "medium" to "Medium", "large" to "Large"),
                                    config.captionFontSize
                                ) { config = config.copy(captionFontSize = it) }
                                OptionGroup(
                                    "Position",
                                    listOf("bottom" to "Bottom", "middle" to "Middle", "top" to "Top"),
                                    config.captionPosition
                                ) { config = config.copy(captionPosition = it) }

                                OptionGroup(
                                    "4. Color Look",
                                    listOf(
                                        "auto" to "✨ AI Auto",
                                        "natural_true" to "Natural True",
                                        "warm_golden" to "Warm Golden Kitchen",
                                        "golden_hour" to "Golden Hour",
                                        "vibrant_pop" to "Vibrant Reels Pop",
                                        "crisp_bright" to "Crisp & Bright",
                                        "soft_pastel" to "Soft Pastel",
                                        "teal_orange" to "Teal & Orange Cinematic",
                                        "cinematic" to "Cinematic Moody",
                                        "moody_dark" to "Moody Dark",
                                        "vintage_film" to "Nani's Vintage Film",
                                        "festive_glow" to "Festive Glow"
                                    ),
                                    config.colorLook
                                ) { config = config.copy(colorLook = it) }

                                OptionGroup(
                                    "5. Transitions",
                                    listOf(
                                        "auto" to "✨ AI Auto",
                                        "cut" to "Cut",
                                        "fade" to "Fade",
                                        "dissolve" to "Dissolve",
                                        "fadeblack" to "Fadeblack",
                                        "smoothleft" to "Smoothleft",
                                        "smoothright" to "Smoothright",
                                        "slideleft" to "Slideleft",
                                        "slideup" to "Slideup",
                                        "zoomin" to "Zoomin",
                                        "wipeleft" to "Wipeleft",
                                        "circleopen" to "Circleopen",
                                        "radial" to "Radial",
                                        "pixelize" to "Pixelize"
                                    ),
                                    config.transition
                                ) { config = config.copy(transition = it) }

                                OptionGroup(
                                    "5b. Story Coverage Depth",
                                    listOf(
                                        "quick_reel" to "Quick Reel",
                                        "full_story" to "Full Story (Steps+Jokes)",
                                        "chaptered_long" to "Chaptered Complete"
                                    ),
                                    config.editMode
                                ) { config = config.copy(editMode = it) }

                                Text("6. Pacing & Overlays", fontSize = 12.sp, fontWeight = FontWeight.Bold, color = Charcoal)
                                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                                    FilterChip(
                                        selected = config.speed > 1.05,
                                        onClick = { config = config.copy(speed = 1.15, clipDuration = 2.0) },
                                        label = { Text("Fast 1.15x", fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                                    )
                                    FilterChip(
                                        selected = config.speed in 0.95..1.05,
                                        onClick = { config = config.copy(speed = 1.0, clipDuration = 3.0) },
                                        label = { Text("Normal 1.0x", fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                                    )
                                    FilterChip(
                                        selected = config.speed < 0.95,
                                        onClick = { config = config.copy(speed = 0.9, clipDuration = 4.0) },
                                        label = { Text("Slow 0.9x", fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                                    )
                                    FilterChip(
                                        selected = config.addCaptions,
                                        onClick = { config = config.copy(addCaptions = !config.addCaptions) },
                                        label = { Text(if (config.addCaptions) "Captions ON" else "Captions OFF", fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                                    )
                                    FilterChip(
                                        selected = config.showStepBadges,
                                        onClick = { config = config.copy(showStepBadges = !config.showStepBadges) },
                                        label = { Text("Step Badges", fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                                    )
                                    FilterChip(
                                        selected = config.showOutro,
                                        onClick = { config = config.copy(showOutro = !config.showOutro) },
                                        label = { Text("Outro", fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                                    )
                                    FilterChip(
                                        selected = config.smartSequence,
                                        onClick = { config = config.copy(smartSequence = !config.smartSequence) },
                                        label = { Text("Smart Order", fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                                    )
                                    FilterChip(
                                        selected = showTextInputs,
                                        onClick = { showTextInputs = !showTextInputs },
                                        label = { Text("Edit Text", fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                                    )
                                }

                                if (showTextInputs) {
                                    OutlinedTextField(
                                        value = config.title,
                                        onValueChange = { config = config.copy(title = it) },
                                        label = { Text("Opening Title") },
                                        singleLine = true,
                                        modifier = Modifier.fillMaxWidth()
                                    )
                                    selectedIds.forEachIndexed { idx, cid ->
                                        OutlinedTextField(
                                            value = customCaptions[cid] ?: "",
                                            onValueChange = { txt -> customCaptions = customCaptions + (cid to txt) },
                                            label = { Text("Clip #${idx + 1} caption (blank = AI)") },
                                            singleLine = true,
                                            modifier = Modifier.fillMaxWidth()
                                        )
                                    }
                                }
                            }
                        }
                    }
                }

                // B. EXPANDABLE BOTTOM AI VIDEO EDITOR CHATBOT HISTORY + QUICK PRESETS
                AnimatedVisibility(visible = chatExpanded) {
                    Column(
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(16.dp))
                            .background(Color(0xFFF8FAFC))
                            .border(1.dp, Color(0xFFE2E8F0), RoundedCornerShape(16.dp))
                            .padding(10.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                            Text("AI Video Editor Assistant", fontSize = 13.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
                            Row {
                                TextButton(
                                    onClick = { scope.launch { chatHistory = ApiClient.clearEditorChatHistory() } },
                                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp)
                                ) {
                                    Text("Clear", fontSize = 12.sp, color = Terracotta, fontWeight = FontWeight.Bold)
                                }
                                TextButton(
                                    onClick = { chatExpanded = false },
                                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp)
                                ) {
                                    Text("Hide", fontSize = 12.sp, color = SlateMuted, fontWeight = FontWeight.Bold)
                                }
                            }
                        }

                        Column(
                            Modifier.fillMaxWidth().heightIn(max = 130.dp).verticalScroll(rememberScrollState()),
                            verticalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            chatHistory.takeLast(6).forEach { msg ->
                                Row(
                                    Modifier.fillMaxWidth(),
                                    horizontalArrangement = if (msg.isUser) Arrangement.End else Arrangement.Start
                                ) {
                                    Surface(
                                        color = if (msg.isUser) Terracotta else Color.White,
                                        shape = RoundedCornerShape(14.dp),
                                        border = if (msg.isUser) null else BorderStroke(1.dp, Color(0xFFE2E8F0))
                                    ) {
                                        Text(
                                            if (msg.isUser) androidx.compose.ui.text.AnnotatedString(msg.text) else renderMarkdown(msg.text),
                                            color = if (msg.isUser) Color.White else Charcoal,
                                            fontSize = 12.sp,
                                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp).widthIn(max = 260.dp)
                                        )
                                    }
                                }
                            }
                            if (isChatBusy) {
                                Text("Nani AI Director is thinking / rendering...", fontSize = 11.sp, fontWeight = FontWeight.Bold, color = Saffron)
                            }
                        }

                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                            listOf(
                                "Which music fits Gajar Halwa?",
                                "Fast festive reel + neon captions",
                                "Vintage look + calm lofi music",
                                "Traditional sitar + classic white"
                            ).forEach { suggestion ->
                                AssistChip(
                                    onClick = { executeChatCommand(suggestion) },
                                    label = { Text(suggestion, fontSize = 11.sp) }
                                )
                            }
                        }
                    }
                }

                // C. ALWAYS-READY BOTTOM VOICE + TEXT CHATBOT BAR
                Row(
                    Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    IconButton(
                        enabled = !isEditing,
                        onClick = { onStartVoice { spoken -> executeChatCommand(spoken) } },
                        modifier = Modifier.size(46.dp).clip(CircleShape).background(Terracotta)
                    ) {
                        Icon(Icons.Rounded.Mic, "Speak command", tint = Color.White)
                    }

                    OutlinedTextField(
                        value = chatInput,
                        onValueChange = { chatInput = it },
                        placeholder = { Text("Tell AI to edit (e.g. neon, fast, sitar)...", fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                        singleLine = true,
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier.weight(1f),
                        trailingIcon = {
                            IconButton(onClick = { chatExpanded = !chatExpanded; if (chatExpanded) showCustomize = false }) {
                                Icon(if (chatExpanded) Icons.Rounded.ExpandMore else Icons.Rounded.Forum, null, tint = Charcoal)
                            }
                        }
                    )

                    IconButton(
                        enabled = !isEditing && chatInput.isNotBlank(),
                        onClick = { executeChatCommand(chatInput) },
                        modifier = Modifier.size(46.dp).clip(CircleShape).background(if (chatInput.isNotBlank()) Charcoal else Color(0xFFE2E8F0))
                    ) {
                        Icon(Icons.Rounded.Send, "Apply AI edit", tint = if (chatInput.isNotBlank()) Color.White else SlateMuted)
                    }
                }
            }
        }
    }
}

@Composable
private fun OptionGroup(
    label: String,
    options: List<Pair<String, String>>,
    selectedKey: String,
    onSelect: (String) -> Unit
) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(label, fontSize = 12.sp, fontWeight = FontWeight.Bold, color = Charcoal)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
            options.forEach { (key, title) ->
                FilterChip(
                    selected = selectedKey == key,
                    onClick = { onSelect(key) },
                    label = { Text(title, fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                )
            }
        }
    }
}

@Composable
private fun ColorSwatchRow(
    label: String,
    selectedHex: String,
    includeNone: Boolean = false,
    onSelect: (String) -> Unit
) {
    val swatches = listOf(
        "#FFFFFF", "#FDE047", "#38BDF8", "#FB7185",
        "#4ADE80", "#FB923C", "#0F172A", "#EA580C", "#7C3AED"
    )
    var showCustomInput by remember { mutableStateOf(false) }
    var hexDraft by remember(selectedHex) { mutableStateOf(if (selectedHex.startsWith("#")) selectedHex else "#FDE047") }
    val hexRegex = remember { Regex("^#[0-9A-Fa-f]{6}$") }

    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(label, fontSize = 12.sp, fontWeight = FontWeight.Bold, color = Charcoal)
            Text(
                text = when {
                    selectedHex.isBlank() -> "Auto"
                    selectedHex.equals("none", ignoreCase = true) -> "None"
                    else -> selectedHex.uppercase()
                },
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
                color = SlateMuted
            )
        }
        Row(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.horizontalScroll(rememberScrollState())
        ) {
            FilterChip(
                selected = selectedHex.isBlank(),
                onClick = { showCustomInput = false; onSelect("") },
                label = { Text("Auto", fontSize = 11.sp, fontWeight = FontWeight.Bold) }
            )
            if (includeNone) {
                FilterChip(
                    selected = selectedHex.equals("none", ignoreCase = true),
                    onClick = { showCustomInput = false; onSelect("none") },
                    label = { Text("None", fontSize = 11.sp, fontWeight = FontWeight.Bold) }
                )
            }
            swatches.forEach { hex ->
                val isSelected = selectedHex.equals(hex, ignoreCase = true)
                val parsedColor = remember(hex) {
                    runCatching { Color(android.graphics.Color.parseColor(hex)) }.getOrDefault(Color.White)
                }
                Box(
                    modifier = Modifier
                        .size(30.dp)
                        .clip(CircleShape)
                        .background(parsedColor)
                        .border(
                            width = if (isSelected) 3.dp else 1.5.dp,
                            color = if (isSelected) Terracotta else Color(0xFFCBD5E1),
                            shape = CircleShape
                        )
                        .clickable { showCustomInput = false; onSelect(hex) },
                    contentAlignment = Alignment.Center
                ) {
                    if (isSelected) {
                        val checkTint = if (hex.equals("#0F172A", ignoreCase = true) || hex.equals("#7C3AED", ignoreCase = true)) {
                            Color.White
                        } else {
                            Charcoal
                        }
                        Icon(Icons.Rounded.Check, contentDescription = null, tint = checkTint, modifier = Modifier.size(16.dp))
                    }
                }
            }
            FilterChip(
                selected = showCustomInput || (selectedHex.startsWith("#") && swatches.none { it.equals(selectedHex, ignoreCase = true) }),
                onClick = { showCustomInput = !showCustomInput },
                label = { Text("#Hex", fontSize = 11.sp, fontWeight = FontWeight.Bold) }
            )
        }
        AnimatedVisibility(visible = showCustomInput) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
            ) {
                OutlinedTextField(
                    value = hexDraft,
                    onValueChange = { hexDraft = it.take(7) },
                    placeholder = { Text("#RRGGBB", fontSize = 12.sp) },
                    singleLine = true,
                    modifier = Modifier.weight(1f)
                )
                Button(
                    enabled = hexRegex.matches(hexDraft.trim()),
                    onClick = {
                        onSelect(hexDraft.trim().uppercase())
                        showCustomInput = false
                    },
                    shape = RoundedCornerShape(12.dp)
                ) {
                    Text("Apply", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ClipGridCard(
    clip: EditorClip,
    isSelected: Boolean,
    orderNumber: Int,
    modifier: Modifier,
    onTap: () -> Unit,
    onLongPress: () -> Unit
) {
    val thumb by produceState<Bitmap?>(initialValue = thumbCache[clip.videoUrl], clip.videoUrl) {
        if (thumbCache.containsKey(clip.videoUrl)) {
            value = thumbCache[clip.videoUrl]
        } else {
            val bmp = withContext(Dispatchers.IO) {
                runCatching {
                    val retriever = MediaMetadataRetriever()
                    retriever.setDataSource(clip.videoUrl, HashMap())
                    val frame = retriever.getFrameAtTime(500_000)
                    retriever.release()
                    frame
                }.getOrNull()
            }
            thumbCache[clip.videoUrl] = bmp
            value = bmp
        }
    }

    Card(
        shape = RoundedCornerShape(18.dp),
        border = BorderStroke(if (isSelected) 2.5.dp else 1.dp, if (isSelected) Terracotta else AmberBorder),
        colors = CardDefaults.cardColors(containerColor = Color.White),
        modifier = modifier.combinedClickable(onClick = onTap, onLongClick = onLongPress)
    ) {
        Column {
            Box(Modifier.fillMaxWidth().height(145.dp).background(Charcoal)) {
                if (thumb != null) {
                    Image(
                        bitmap = thumb!!.asImageBitmap(),
                        contentDescription = clip.title,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize()
                    )
                } else {
                    Icon(Icons.Rounded.Movie, null, tint = Color(0xFF94A3B8), modifier = Modifier.align(Alignment.Center).size(36.dp))
                }

                Box(
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(8.dp)
                        .size(28.dp)
                        .clip(CircleShape)
                        .background(if (isSelected) Terracotta else Color.Black.copy(alpha = 0.55f))
                        .border(1.dp, Color.White, CircleShape),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        if (isSelected) "$orderNumber" else "+",
                        color = Color.White,
                        fontWeight = FontWeight.ExtraBold,
                        fontSize = 13.sp
                    )
                }
            }
            Column(Modifier.padding(10.dp)) {
                Text(clip.title, fontWeight = FontWeight.Bold, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, color = Charcoal)
                Text(clip.source, fontSize = 11.sp, color = SlateMuted)
            }
        }
    }
}
