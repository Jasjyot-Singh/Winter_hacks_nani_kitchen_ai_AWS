package com.naniskitchen.ai

data class IngredientItem(
    val name: String,
    val originalExpression: String,
    val estimatedQuantity: Double,
    val unit: String,
    val needsUserConfirmation: Boolean
)

data class TimelineStep(
    val stepNumber: Int,
    val timestampStart: String,
    val timestampEnd: String,
    val translatedInstruction: String,
    val visualCue: String
)

data class RecipeItem(
    val recipeId: String,
    val title: String,
    val cuisine: String,
    val prepTimeMinutes: Int,
    val cookTimeMinutes: Int,
    val servings: Int,
    val verificationStatus: String,
    val ingredients: List<IngredientItem>,
    val timeline: List<TimelineStep>,
    val description: String = "",
    val tips: List<String> = emptyList()
)

data class EditedVideo(
    val videoId: String,
    val title: String,
    val createdAt: String,
    val videoUrl: String
)

/** What the "Add a new dish" form sends to the backend. */
data class NewDish(
    val title: String,
    val priceInr: Int,
    val addToMenu: Boolean,
    val ingredients: List<String>,
    val steps: List<String>,
    val servings: Int = 4,
    val prepMinutes: Int = 15,
    val cookMinutes: Int = 30,
    val description: String = ""
)

data class RecordingClip(
    val id: String,
    val title: String,
    val duration: String,
    val date: String,
    val localUri: String? = null
)

data class SeasonalRec(
    val dishName: String,
    val festival: String,
    val reason: String,
    val inStock: List<String>,
    val missing: List<String>,
    val priceInr: Int
)

data class MenuEntry(val name: String, val priceInr: Int)
data class StockEntry(val name: String, val available: Double, val unit: String, val lowStock: Boolean)
data class ChatMsg(val isUser: Boolean, val text: String)

data class EditorClip(
    val clipId: String,
    val title: String,
    val filename: String,
    val source: String,
    val videoUrl: String
)

data class AiSegmentInfo(
    val clipName: String,
    val startSec: Double,
    val endSec: Double,
    val motionScore: Double,
    val caption: String,
    val role: String = ""
)

data class EditorConfig(
    val stylePreset: String = "",
    val captionStyle: String = "auto",
    val captionAnimation: String = "auto",
    val captionColor: String = "",
    val captionHighlightColor: String = "",
    val captionBgColor: String = "",
    val captionFontSize: String = "medium",
    val captionPosition: String = "bottom",
    val musicTrack: String = "auto",
    val colorLook: String = "auto",
    val transition: String = "auto",
    val clipDuration: Double = 3.0,
    val speed: Double = 1.0,
    val showStepBadges: Boolean = true,
    val showOutro: Boolean = true,
    val smartSequence: Boolean = true,
    val editMode: String = "full_story",
    val addCaptions: Boolean = true,
    val format: String = "VERTICAL_9_16",
    val title: String = "Nani's Kitchen Special",
    /** Extra options set by the AI Video Director chat (captionFont, vfxLevel, particles, hookHeadline, ctaText, stickers, jumpCuts...), kept as JSON. */
    val extraJson: String = "{}"
)

data class EditorResult(
    val status: String,
    val format: String,
    val clipCount: Int,
    val editedVideoUrl: String,
    val segments: List<AiSegmentInfo>,
    val styleApplied: String = "",
    val appliedConfig: EditorConfig? = null,
    val qaPassed: Boolean? = null,
    val plannerSource: String = "",
    val durationReason: String = "",
    val totalDurationSec: Double? = null,
    val transcriptSummary: String = "",
    val storyCoherenceScore: Int? = null,
    val storyClarityScore: Int? = null,
    val storyEmotionScore: Int? = null,
    val storyLogLine: String = "",
    val storyVerified: Boolean? = null,
    val storyVisualScore: Int? = null
)

data class EditorAiCommandResult(
    val reply: String,
    val appliedConfig: EditorConfig,
    val selectedClipIds: List<String>,
    val editedResult: EditorResult?
)


// ---------------------------------------------------------------- Nani hardware (pendant camera + mic)
object RecordingModes {
    const val PHONE = "PHONE_CAM_PHONE_MIC"          // 1. phone camera + phone mic
    const val PHONE_CAM_HW_MIC = "PHONE_CAM_HW_MIC"  // 2. phone camera + Nani (hardware) mic
    const val HW = "HW_CAM_HW_MIC"                   // 3. Nani camera + Nani mic
    const val HW_CAM_PHONE_MIC = "HW_CAM_PHONE_MIC"  // 4. Nani camera + phone mic

    fun needsNaniMic(mode: String) = mode == PHONE_CAM_HW_MIC || mode == HW
    fun needsNaniCamera(mode: String) = mode == HW || mode == HW_CAM_PHONE_MIC
}

data class RecordingModeInfo(val id: String, val label: String, val available: Boolean, val reason: String)

data class HardwareStatus(
    val reachable: Boolean = false,          // backend answered
    val transport: String = "usb",           // "usb" (via laptop hub) or "wifi" (devices talk to a deployed backend)
    val hubOnline: Boolean = false,
    val micReady: Boolean = false,
    val cameraReady: Boolean = false,
    val micPort: String = "",
    val micInfo: String = "",
    val micSimulated: Boolean = false,
    val micLevelDbfs: Double = -120.0,
    val micPeakDbfs: Double = -120.0,
    val micClipping: Boolean = false,
    val micLostPackets: Int = 0,
    val micError: String = "",
    val cameraError: String = "",
    val cameraPort: String = "",
    val cameraInfo: String = "",
    val cameraFps: Double = 0.0,
    val cameraSize: String = "",
    val cameraRotation: Int = 0,
    val cameraFlash: Boolean = false,
    val cameraLogs: List<String> = emptyList(),
    val micLogs: List<String> = emptyList(),
    val wifiDevices: Int = 0,
    val modes: List<RecordingModeInfo> = emptyList()
)

data class MicTestResult(
    val audioUrl: String,
    val durationSec: Double,
    val rmsDbfs: Double,
    val peakDbfs: Double,
    val lostPackets: Int,
    val error: String = ""
)

data class HwSessionStart(val sessionId: String?, val error: String?)
