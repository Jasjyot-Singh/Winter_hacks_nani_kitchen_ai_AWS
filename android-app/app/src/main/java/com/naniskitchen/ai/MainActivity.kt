package com.naniskitchen.ai

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.speech.RecognizerIntent
import android.speech.tts.TextToSpeech
import java.util.Locale
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.core.view.WindowCompat
import kotlinx.coroutines.launch
import java.io.File

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        setContent {
            NanisKitchenApp()
        }
    }
}

@Composable
fun NanisKitchenApp() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    // Setup answers are saved on the phone, so the quick-setup page only appears the very first time
    val profilePrefs = remember { context.getSharedPreferences("nani_profile", android.content.Context.MODE_PRIVATE) }
    var onboarded by remember { mutableStateOf(profilePrefs.getBoolean("onboarded", false)) }
    var kitchenName by remember { mutableStateOf(profilePrefs.getString("kitchenName", null) ?: "Nani's Kitchen") }
    var location by remember { mutableStateOf(profilePrefs.getString("location", null) ?: "Pune, Maharashtra") }
    var cuisine by remember { mutableStateOf(profilePrefs.getString("cuisine", null) ?: "North Indian & Maharashtrian") }
    var language by remember { mutableStateOf(profilePrefs.getString("language", null) ?: "Hindi + English") }

    val editorSession = remember { EditorSession() }
    var screen by remember { mutableStateOf("home") }
    var aiOpen by remember { mutableStateOf(false) }

    var recipes by remember { mutableStateOf<List<RecipeItem>>(emptyList()) }
    var selectedRecipe by remember { mutableStateOf<RecipeItem?>(null) }
    var editedVideos by remember { mutableStateOf<List<EditedVideo>>(emptyList()) }
    var selectedVideo by remember { mutableStateOf<EditedVideo?>(null) }
    var addDishOpen by remember { mutableStateOf(false) }
    var addDishPrefill by remember { mutableStateOf("") }
    var seasonal by remember { mutableStateOf<List<SeasonalRec>>(emptyList()) }
    var menuItems by remember { mutableStateOf<List<MenuEntry>>(emptyList()) }
    var inventory by remember { mutableStateOf<List<StockEntry>>(emptyList()) }
    var recordings by remember {
        mutableStateOf(
            listOf(
                RecordingClip("rec_01", "Gajar Ka Halwa — Morning Session", "14:05", "Today"),
                RecordingClip("rec_02", "Til-Gud Laddoo Roasting", "08:20", "Yesterday")
            )
        )
    }
    var editorClips by remember { mutableStateOf<List<EditorClip>>(emptyList()) }
    var recordedVideoUri by remember { mutableStateOf<String?>(null) }
    var pendingDishHint by rememberSaveable { mutableStateOf("Winter Cooking Session") }
    var pendingCaptureUri by rememberSaveable { mutableStateOf<Uri?>(null) }

    // --- Nani hardware recording (3 modes) + server address (laptop today, deployed later)
    val prefs = remember { context.getSharedPreferences("nani_prefs", android.content.Context.MODE_PRIVATE) }
    var serverUrl by remember { mutableStateOf(prefs.getString("server_url", "") ?: "") }
    LaunchedEffect(Unit) { ApiClient.setServer(serverUrl) }
    var recordMode by remember { mutableStateOf(prefs.getString("record_mode", RecordingModes.PHONE) ?: RecordingModes.PHONE) }
    var recordSheetOpen by remember { mutableStateOf(false) }
    var pendingHwSession by rememberSaveable { mutableStateOf<String?>(null) }      // mode 2: hardware mic running while phone films
    var hwRecSession by remember { mutableStateOf<String?>(null) }          // mode 3: full hardware recording
    var hwRecStartedAt by remember { mutableLongStateOf(0L) }
    var hwRecProcessing by remember { mutableStateOf(false) }
    var hwNotice by remember { mutableStateOf<String?>(null) }
    // mode 4 (Nani camera + phone mic): the phone records the sound itself
    var hwRecMode by remember { mutableStateOf(RecordingModes.HW) }
    var phoneRecorder by remember { mutableStateOf<android.media.MediaRecorder?>(null) }
    var phoneAudioFile by remember { mutableStateOf<File?>(null) }
    var phoneLeadMs by remember { mutableLongStateOf(0L) }
    var retryMode4 by remember { mutableStateOf(false) }
    val audioPermLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) retryMode4 = true else hwNotice = "Microphone permission is needed to record sound with the phone."
    }

    var chatMessages by remember {
        mutableStateOf(listOf(ChatMsg(false, "Namaste Nani! Ask me anything about your winter menu, stock, or festival specials.")))
    }
    var chatSuggestions by remember {
        mutableStateOf(listOf("Check low stock", "Add Plum Cake to menu at ₹350", "What can I cook today?"))
    }
    var chatLoading by remember { mutableStateOf(false) }
    var ttsEnabled by remember { mutableStateOf(true) }

    val tts = remember {
        var instance: TextToSpeech? = null
        instance = TextToSpeech(context) { status ->
            if (status == TextToSpeech.SUCCESS) {
                instance?.language = Locale("en", "IN")
            }
        }
        instance
    }
    DisposableEffect(Unit) {
        onDispose { tts.stop(); tts.shutdown() }
    }

    fun sendChatQuery(query: String) {
        chatMessages = chatMessages + ChatMsg(true, query)
        chatLoading = true
        scope.launch {
            val (reply, sugs) = ApiClient.advisorChat(query)
            chatMessages = chatMessages + ChatMsg(false, reply)
            if (sugs.isNotEmpty()) chatSuggestions = sugs
            chatLoading = false
            if (ttsEnabled) {
                tts.speak(stripMarkdown(reply), TextToSpeech.QUEUE_FLUSH, null, "nani_reply")
            }
            // Refresh live menu & inventory in case AI agent updated them
            menuItems = ApiClient.getMenu()
            inventory = ApiClient.getInventory()
        }
    }

    var pendingVoiceCallback by remember { mutableStateOf<((String) -> Unit)?>(null) }

    val voiceLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
        if (res.resultCode == Activity.RESULT_OK) {
            val spoken = res.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()
            if (!spoken.isNullOrBlank()) {
                val cb = pendingVoiceCallback
                pendingVoiceCallback = null
                if (cb != null) cb(spoken) else sendChatQuery(spoken)
            }
        } else {
            pendingVoiceCallback = null
        }
    }

    val startVoiceInputFor: ((String) -> Unit, String) -> Unit = { callback, promptText ->
        tts.stop()
        pendingVoiceCallback = callback
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "en-IN")
            putExtra(RecognizerIntent.EXTRA_PROMPT, promptText)
        }
        runCatching { voiceLauncher.launch(intent) }
    }

    val dictateRecipe: (String, (String) -> Unit) -> Unit = { prompt, cb ->
        tts.stop()
        pendingVoiceCallback = cb
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "hi-IN")   // understands Hindi/Hinglish; English words come through too
            putExtra(RecognizerIntent.EXTRA_PROMPT, prompt)
        }
        runCatching { voiceLauncher.launch(intent) }
    }

    LaunchedEffect(screen) {
        recipes = ApiClient.getRecipes()
        ApiClient.getEditedVideos()?.let { editedVideos = it }
        seasonal = ApiClient.getSeasonal()
        menuItems = ApiClient.getMenu()
        inventory = ApiClient.getInventory()
        editorClips = ApiClient.getEditorClips()
        if (chatMessages.size <= 1) {
            val savedChat = ApiClient.getChatHistory()
            if (savedChat.isNotEmpty()) chatMessages = savedChat
        }
    }

    val galleryLauncher = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) {
            scope.launch {
                val bytes = runCatching { ApiClient.readBytes(context.contentResolver.openInputStream(uri)) }.getOrNull()
                if (bytes != null) {
                    val uploaded = ApiClient.uploadEditorClip(bytes, "Gallery Clip", "From Gallery")
                    if (uploaded != null) editorClips = listOf(uploaded) + editorClips
                }
            }
        }
    }

    val videoLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CaptureVideo()) { success ->
        if (!success && pendingHwSession != null) {
            val sid = pendingHwSession!!
            pendingHwSession = null
            scope.launch { ApiClient.cancelHardwareSession(sid) }
        }
        if (success && pendingCaptureUri != null) {
            val uri = pendingCaptureUri!!
            recordedVideoUri = uri.toString()
            val newClip = RecordingClip("rec_${System.currentTimeMillis() % 10000}", pendingDishHint, "Just now", "Today", uri.toString())
            recordings = listOf(newClip) + recordings
            val hwSid = pendingHwSession
            pendingHwSession = null
            scope.launch {
                val bytes = runCatching { ApiClient.readBytes(context.contentResolver.openInputStream(uri)) }.getOrNull()
                if (hwSid != null) {
                    // Mode 2: stop the Nani mic, then let the backend swap in its (auto-synced) audio
                    val (_, stopErr) = ApiClient.stopHardwareSession(hwSid)
                    if (bytes != null) {
                        val (clip, warn) = ApiClient.uploadHardwareSessionVideo(hwSid, bytes, pendingDishHint)
                        if (clip != null) editorClips = listOf(clip) + editorClips
                        val msg = warn ?: stopErr
                        hwNotice = if (clip == null) "Upload failed: ${msg ?: "unknown error"}"
                                   else if (msg != null) "Saved, but: $msg" else "Saved with Nani mic audio (auto-synced)."
                    }
                } else if (bytes != null) {
                    val uploaded = ApiClient.uploadEditorClip(bytes, pendingDishHint, "Live Camera")
                    if (uploaded != null) editorClips = listOf(uploaded) + editorClips
                }
                if (hwSid == null) ApiClient.createAndCompleteSession(pendingDishHint, bytes)
            }
            if (screen != "recordings") screen = "recordings"
        }
    }

    val permLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { grants ->
        if (grants.values.all { it }) {
            val outFile = File(context.cacheDir, "nani_${System.currentTimeMillis()}.mp4")
            val uri = FileProvider.getUriForFile(context, "com.naniskitchen.ai.fileprovider", outFile)
            pendingCaptureUri = uri
            videoLauncher.launch(uri)
        }
    }

    fun startRealCamera(dish: String) {
        pendingDishHint = dish
        val camOk = ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
        val audOk = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        if (camOk && audOk) {
            val outFile = File(context.cacheDir, "nani_${System.currentTimeMillis()}.mp4")
            val uri = FileProvider.getUriForFile(context, "com.naniskitchen.ai.fileprovider", outFile)
            pendingCaptureUri = uri
            videoLauncher.launch(uri)
        } else {
            permLauncher.launch(arrayOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO))
        }
    }

    fun startRecording(mode: String, dish: String) {
        recordSheetOpen = false
        pendingDishHint = dish
        when (mode) {
            RecordingModes.PHONE -> startRealCamera(dish)
            RecordingModes.PHONE_CAM_HW_MIC -> scope.launch {
                val r = ApiClient.startHardwareSession(mode, dish)
                if (r.sessionId == null) { hwNotice = "Nani mic could not start: ${r.error}"; return@launch }
                pendingHwSession = r.sessionId
                startRealCamera(dish)
            }
            RecordingModes.HW -> scope.launch {
                val r = ApiClient.startHardwareSession(mode, dish)
                if (r.sessionId == null) { hwNotice = "Nani hardware could not start: ${r.error}"; return@launch }
                hwRecMode = mode
                hwRecProcessing = false
                hwRecStartedAt = System.currentTimeMillis()
                hwRecSession = r.sessionId
            }
            RecordingModes.HW_CAM_PHONE_MIC -> {
                if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                    audioPermLauncher.launch(Manifest.permission.RECORD_AUDIO)
                } else scope.launch {
                    val file = File(context.cacheDir, "nani_phone_audio_${System.currentTimeMillis()}.m4a")
                    val rec = runCatching { startPhoneAudioRecorder(context, file) }.getOrElse {
                        hwNotice = "Phone mic could not start: ${it.message}"; return@launch
                    }
                    // Clock sync: phone recorder starts first; the laptop starts the camera recording during the
                    // request. Its start ~ the request midpoint, so the audio leads it by (midpoint - recorderStart).
                    val a0 = android.os.SystemClock.elapsedRealtime()
                    val r0 = android.os.SystemClock.elapsedRealtime()
                    val r = ApiClient.startHardwareSession(mode, dish)
                    val r1 = android.os.SystemClock.elapsedRealtime()
                    if (r.sessionId == null) {
                        runCatching { rec.stop() }; rec.release(); file.delete()
                        hwNotice = "Nani camera could not start: ${r.error}"; return@launch
                    }
                    phoneLeadMs = (r0 + r1) / 2 - a0
                    phoneRecorder = rec
                    phoneAudioFile = file
                    hwRecMode = mode
                    hwRecProcessing = false
                    hwRecStartedAt = System.currentTimeMillis()
                    hwRecSession = r.sessionId
                }
            }
        }
    }

    LaunchedEffect(retryMode4) {
        if (retryMode4) { retryMode4 = false; startRecording(RecordingModes.HW_CAM_PHONE_MIC, pendingDishHint) }
    }

    if (!onboarded) {
        WelcomeScreen { k, l, c, lang ->
            kitchenName = k; location = l; cuisine = c; language = lang
            onboarded = true
            profilePrefs.edit().putBoolean("onboarded", true).putString("kitchenName", k).putString("location", l)
                .putString("cuisine", c).putString("language", lang).apply()
        }
        return
    }

    // Prevent hardware/gesture Back button from exiting the app on sub-screens
    BackHandler(enabled = aiOpen || screen != "home") {
        when {
            aiOpen -> { tts.stop(); aiOpen = false }
            screen == "recipe_details" -> screen = "kitchen"
            screen == "video_player" -> screen = "library"
            screen == "recordings" -> screen = "create"
            else -> screen = "home"
        }
    }

    Scaffold(
        containerColor = CreamBg,
        topBar = {
            Surface(color = CreamBg, shadowElevation = 1.dp) {
                Row(
                    Modifier
                        .fillMaxWidth()
                        .statusBarsPadding()
                        .padding(horizontal = 20.dp, vertical = 14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text("Namaste, Nani!", fontSize = 22.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
                        Text(kitchenName, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Saffron)
                    }
                    Box(
                        Modifier
                            .size(44.dp)
                            .clip(CircleShape)
                            .background(AmberLight)
                            .clickable { screen = "profile" },
                        contentAlignment = Alignment.Center
                    ) {
                        Icon(Icons.Rounded.Person, null, tint = Color(0xFF78350F))
                    }
                }
            }
        },
        floatingActionButton = {
            if (screen == "kitchen") {
                Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    SmallFloatingActionButton(
                        onClick = { aiOpen = true }, containerColor = Charcoal, contentColor = Color.White, shape = CircleShape
                    ) { Icon(Icons.Rounded.AutoAwesome, "Ask AI") }
                    FloatingActionButton(
                        onClick = { addDishPrefill = ""; addDishOpen = true },
                        containerColor = Terracotta, contentColor = Color.White, shape = CircleShape
                    ) { Icon(Icons.Rounded.Add, "Add a new dish", modifier = Modifier.size(30.dp)) }
                }
            } else if (screen !in listOf("recordings", "create", "recipe_details", "video_player")) {
                ExtendedFloatingActionButton(
                    onClick = { aiOpen = true },
                    containerColor = Charcoal,
                    contentColor = Color.White,
                    shape = RoundedCornerShape(28.dp)
                ) {
                    Icon(Icons.Rounded.AutoAwesome, null)
                    Spacer(Modifier.width(8.dp))
                    Text("Ask AI", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                }
            }
        },
        bottomBar = {
            NavigationBar(containerColor = Color.White, tonalElevation = 4.dp) {
                val tabs = listOf(
                    Triple("home", "Home", Icons.Rounded.Home),
                    Triple("create", "Create", Icons.Rounded.AddCircle),
                    Triple("kitchen", "Kitchen", Icons.Rounded.Storefront),
                    Triple("library", "Library", Icons.Rounded.MenuBook)
                )
                tabs.forEach { (id, label, icon) ->
                    val selected = screen == id ||
                        (id == "create" && screen == "recordings") ||
                        (id == "kitchen" && screen == "recipe_details") ||
                        (id == "library" && screen == "video_player")
                    NavigationBarItem(
                        selected = selected,
                        onClick = { screen = id },
                        icon = { Icon(icon, null) },
                        label = { Text(label, fontWeight = FontWeight.Bold) },
                        colors = NavigationBarItemDefaults.colors(
                            selectedIconColor = Terracotta,
                            selectedTextColor = Terracotta,
                            indicatorColor = Color(0xFFFFF7ED)
                        )
                    )
                }
            }
        }
    ) { padding ->
        Box(Modifier.padding(padding).fillMaxSize()) {
            AnimatedContent(targetState = screen, label = "nav") { current ->
                when (current) {
                    "home" -> HomeScreen(
                        location = location,
                        recipesCount = recipes.size,
                        videosCount = editedVideos.size,
                        lowStockCount = inventory.count { it.lowStock },
                        onNavigate = { screen = it },
                        onOpenAI = { aiOpen = true }
                    )
                    "create", "recordings" -> EditorLabScreen(
                        session = editorSession,
                        appScope = scope,
                        clips = editorClips,
                        onUploadGallery = { galleryLauncher.launch("video/*") },
                        onRecordLive = { recordSheetOpen = true },
                        onRunAiEdit = { ids, config, customCaps ->
                            ApiClient.mergeEditClips(ids, config, customCaps)
                        },
                        onRunAiCommand = { cmd, ids, config, customCaps ->
                            ApiClient.editorAiCommand(cmd, ids, config, customCaps)
                        },
                        onStartVoice = { cb -> startVoiceInputFor(cb, "Tell Nani's Video Editor what to change...") },
                        onSpeakReply = { txt ->
                            if (ttsEnabled) tts.speak(stripMarkdown(txt), TextToSpeech.QUEUE_FLUSH, null, "nani_editor_reply")
                        }
                    )
                    "recipe_details" -> selectedRecipe?.let { rec ->
                        RecipeScreen(
                            recipe = rec,
                            onMenu = menuItems.any { sameDish(it.name, rec.title) },
                            onBack = { screen = "kitchen" },
                            onToggleMenu = {
                                scope.launch {
                                    val existing = menuItems.firstOrNull { sameDish(it.name, rec.title) }
                                    menuItems = if (existing != null) ApiClient.removeMenuItem(existing.name) else ApiClient.addMenuItem(rec.title, 180)
                                }
                            },
                            onDelete = {
                                scope.launch {
                                    if (ApiClient.deleteRecipe(rec.recipeId)) {
                                        recipes = ApiClient.getRecipes()
                                        selectedRecipe = null
                                        screen = "kitchen"
                                    }
                                }
                            }
                        )
                    }
                    "kitchen" -> KitchenScreen(
                        menuItems = menuItems,
                        recipes = recipes,
                        seasonal = seasonal,
                        onRemoveFromMenu = { name -> scope.launch { menuItems = ApiClient.removeMenuItem(name) } },
                        onAddToMenu = { name, price -> scope.launch { menuItems = ApiClient.addMenuItem(name, price) } },
                        onViewRecipe = { rec -> selectedRecipe = rec; screen = "recipe_details" },
                        onAddRecipeFor = { dish -> addDishPrefill = dish; addDishOpen = true },
                        onDeleteRecipe = { rec ->
                            scope.launch {
                                if (ApiClient.deleteRecipe(rec.recipeId)) recipes = ApiClient.getRecipes()
                            }
                        }
                    )
                    "library" -> LibraryScreen(
                        videos = editedVideos,
                        onPlay = { v -> selectedVideo = v; screen = "video_player" },
                        onDelete = { v ->
                            scope.launch {
                                if (ApiClient.deleteEditedVideo(v.videoId)) ApiClient.getEditedVideos()?.let { editedVideos = it }
                            }
                        },
                        onCreate = { screen = "create" }
                    )
                    "video_player" -> selectedVideo?.let { v -> VideoPlayerScreen(video = v, onBack = { screen = "library" }) }
                    "profile" -> ProfileScreen(
                        kitchenName = kitchenName,
                        location = location,
                        cuisine = cuisine,
                        language = language,
                        onBack = { screen = "home" }
                    )
                }
            }
        }
    }

    if (recordSheetOpen) {
        RecordSheet(
            selectedMode = recordMode,
            onSelectMode = { recordMode = it; prefs.edit().putString("record_mode", it).apply() },
            serverUrl = serverUrl,
            onSetServer = { url ->
                serverUrl = url
                prefs.edit().putString("server_url", url).apply()
                ApiClient.setServer(url)
            },
            onStart = { mode, dish -> startRecording(mode, dish) },
            onDismiss = { recordSheetOpen = false }
        )
    }
    hwRecSession?.let { sid ->
        androidx.compose.ui.window.Dialog(
            onDismissRequest = {},
            properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false, dismissOnBackPress = false, dismissOnClickOutside = false)
        ) {
            HardwareRecordingScreen(
                startedAtMs = hwRecStartedAt,
                processing = hwRecProcessing,
                phoneLevelDbfs = if (hwRecMode == RecordingModes.HW_CAM_PHONE_MIC) ({
                    val amp = runCatching { phoneRecorder?.maxAmplitude ?: 0 }.getOrDefault(0)
                    if (amp <= 0) -90.0 else 20.0 * kotlin.math.log10(amp / 32767.0)
                }) else null,
                onStop = {
                    hwRecProcessing = true
                    scope.launch {
                        if (hwRecMode == RecordingModes.HW_CAM_PHONE_MIC) {
                            val rec = phoneRecorder
                            phoneRecorder = null
                            runCatching { rec?.stop() }
                            rec?.release()
                            val (_, stopErr) = ApiClient.stopHardwareSession(sid)      // laptop builds the camera video
                            val bytes = phoneAudioFile?.let { f -> runCatching { f.readBytes() }.getOrNull() }
                            phoneAudioFile?.delete(); phoneAudioFile = null
                            val (clip, warn) = if (bytes != null) ApiClient.uploadHardwareSessionAudio(sid, bytes, phoneLeadMs, pendingDishHint)
                                               else null to "Phone audio was not recorded"
                            if (clip != null) editorClips = listOf(clip) + editorClips
                            hwNotice = when {
                                clip == null -> "Recording failed: ${warn ?: stopErr ?: "unknown error"}"
                                warn != null -> "Saved, but: $warn"
                                else -> "Saved \"${clip.title}\" - Nani camera video with phone sound."
                            }
                        } else {
                            val (clip, err) = ApiClient.stopHardwareSession(sid)
                            if (clip != null) editorClips = listOf(clip) + editorClips
                            hwNotice = if (clip != null) "Saved \"${clip.title}\" from the Nani camera + mic." else "Recording failed: ${err ?: "unknown error"}"
                        }
                        hwRecSession = null
                        hwRecProcessing = false
                    }
                },
                onCancel = {
                    phoneRecorder?.let { r -> runCatching { r.stop() }; r.release() }
                    phoneRecorder = null
                    phoneAudioFile?.delete(); phoneAudioFile = null
                    scope.launch { ApiClient.cancelHardwareSession(sid) }
                    hwRecSession = null
                }
            )
        }
    }
    hwNotice?.let { msg ->
        AlertDialog(
            onDismissRequest = { hwNotice = null },
            confirmButton = { TextButton(onClick = { hwNotice = null }) { Text("OK", color = Terracotta, fontWeight = FontWeight.Bold) } },
            title = { Text("Recording") },
            text = { Text(msg) }
        )
    }

    if (addDishOpen) {
        AddDishDialog(
            initialName = addDishPrefill,
            onDismiss = { addDishOpen = false },
            onDictate = dictateRecipe,
            onStructure = { text -> ApiClient.structureRecipe(text) },
            onSave = { dish ->
                val ok = ApiClient.createRecipe(dish)
                if (ok) {
                    if (dish.addToMenu) menuItems = ApiClient.addMenuItem(dish.title.trim(), dish.priceInr)
                    recipes = ApiClient.getRecipes()
                }
                ok
            }
        )
    }

    AnimatedVisibility(
        visible = aiOpen,
        enter = slideInVertically { it } + fadeIn(),
        exit = slideOutVertically { it } + fadeOut()
    ) {
        AIAssistantOverlay(
            messages = chatMessages,
            suggestions = chatSuggestions,
            isLoading = chatLoading,
            ttsEnabled = ttsEnabled,
            onToggleTts = {
                ttsEnabled = !ttsEnabled
                if (!ttsEnabled) tts.stop()
            },
            onDismiss = { tts.stop(); aiOpen = false },
            onClear = {
                tts.stop()
                scope.launch {
                    chatMessages = ApiClient.clearChatHistory()
                    chatSuggestions = listOf("Check low stock", "Add Plum Cake to menu at ₹350", "What can I cook today?")
                }
            },
            onVoiceInput = {
                tts.stop()   // stop the assistant talking as soon as Nani wants to speak
                val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE, "en-IN")
                    putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak to Nani's Kitchen AI...")
                }
                runCatching { voiceLauncher.launch(intent) }
            },
            onSend = { query -> sendChatQuery(query) }
        )
    }
}

@Composable
fun AIAssistantOverlay(
    messages: List<ChatMsg>,
    suggestions: List<String>,
    isLoading: Boolean,
    ttsEnabled: Boolean,
    onToggleTts: () -> Unit,
    onDismiss: () -> Unit,
    onClear: () -> Unit,
    onVoiceInput: () -> Unit,
    onSend: (String) -> Unit
) {
    var input by remember { mutableStateOf("") }
    val listState = rememberLazyListState()

    LaunchedEffect(messages.size, isLoading) {
        if (messages.isNotEmpty()) {
            listState.animateScrollToItem(messages.size - 1)
        }
    }

    Surface(modifier = Modifier.fillMaxSize(), color = CreamBg) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .statusBarsPadding()
                .imePadding()
                .navigationBarsPadding()
        ) {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Rounded.AutoAwesome, null, tint = Terracotta)
                    Text("AI Kitchen Assistant", fontSize = 19.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = onToggleTts) {
                        Icon(
                            if (ttsEnabled) Icons.Rounded.VolumeUp else Icons.Rounded.VolumeOff,
                            null,
                            tint = if (ttsEnabled) Terracotta else SlateMuted
                        )
                    }
                    TextButton(onClick = onClear) {
                        Text("Clear", color = Terracotta, fontWeight = FontWeight.Bold)
                    }
                    IconButton(onClick = onDismiss) { Icon(Icons.Rounded.Close, null, tint = Charcoal) }
                }
            }
            HorizontalDivider(color = AmberBorder)

            LazyColumn(
                state = listState,
                modifier = Modifier.weight(1f).fillMaxWidth(),
                contentPadding = PaddingValues(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                items(messages) { m ->
                    Box(
                        modifier = Modifier.fillMaxWidth(),
                        contentAlignment = if (m.isUser) Alignment.CenterEnd else Alignment.CenterStart
                    ) {
                        Box(
                            Modifier
                                .widthIn(max = 290.dp)
                                .clip(RoundedCornerShape(18.dp))
                                .background(if (m.isUser) Terracotta else AmberLight)
                                .padding(14.dp)
                        ) {
                            Text(if (m.isUser) androidx.compose.ui.text.AnnotatedString(m.text) else renderMarkdown(m.text), color = if (m.isUser) Color.White else Charcoal, fontSize = 15.sp, lineHeight = 21.sp)
                        }
                    }
                }
                if (isLoading) {
                    item {
                        Box(
                            Modifier
                                .clip(RoundedCornerShape(18.dp))
                                .background(AmberLight)
                                .padding(horizontal = 14.dp, vertical = 10.dp)
                        ) {
                            Text("Nani AI is checking your kitchen...", color = Saffron, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                        }
                    }
                }
            }

            Row(
                Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 14.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                suggestions.forEach { prompt ->
                    AssistChip(
                        onClick = { if (!isLoading) onSend(prompt) },
                        label = { Text(prompt, fontWeight = FontWeight.Bold, maxLines = 1) }
                    )
                }
            }

            Row(
                Modifier.fillMaxWidth().background(Color.White).padding(horizontal = 14.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                IconButton(
                    enabled = !isLoading,
                    onClick = onVoiceInput,
                    modifier = Modifier.size(50.dp).clip(RoundedCornerShape(16.dp)).background(AmberLight)
                ) {
                    Icon(Icons.Rounded.Mic, null, tint = Terracotta)
                }
                OutlinedTextField(
                    value = input,
                    onValueChange = { input = it },
                    placeholder = { Text("Ask Nani's Kitchen AI...") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(16.dp)
                )
                IconButton(
                    enabled = input.isNotBlank() && !isLoading,
                    onClick = {
                        if (input.isNotBlank()) {
                            onSend(input.trim())
                            input = ""
                        }
                    },
                    modifier = Modifier.size(50.dp).clip(RoundedCornerShape(16.dp)).background(Terracotta)
                ) {
                    Icon(Icons.Rounded.Send, null, tint = Color.White)
                }
            }
        }
    }
}



/** Starts recording the phone's own microphone to an AAC .m4a file (mode 4). */
fun startPhoneAudioRecorder(context: android.content.Context, file: File): android.media.MediaRecorder {
    val rec = if (android.os.Build.VERSION.SDK_INT >= 31) android.media.MediaRecorder(context)
              else @Suppress("DEPRECATION") android.media.MediaRecorder()
    try {
        rec.setAudioSource(android.media.MediaRecorder.AudioSource.MIC)
        rec.setOutputFormat(android.media.MediaRecorder.OutputFormat.MPEG_4)
        rec.setAudioEncoder(android.media.MediaRecorder.AudioEncoder.AAC)
        rec.setAudioSamplingRate(44100)
        rec.setAudioEncodingBitRate(128000)
        rec.setOutputFile(file.absolutePath)
        rec.prepare()
        rec.start()
    } catch (e: Exception) {
        rec.release()
        throw e
    }
    return rec
}
