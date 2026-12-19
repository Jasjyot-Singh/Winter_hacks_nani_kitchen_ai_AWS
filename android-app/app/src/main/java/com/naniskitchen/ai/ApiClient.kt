package com.naniskitchen.ai

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL

object ApiClient {
    private val BUILD_PUBLIC_ORIGIN = BuildConfig.DEFAULT_SERVER_URL.trim().removeSuffix("/").removeSuffix("/api/v1").removeSuffix("/")
    private val DEFAULT_BASE_URLS = (
        (if (BUILD_PUBLIC_ORIGIN.isNotEmpty()) listOf("$BUILD_PUBLIC_ORIGIN/api/v1") else emptyList()) +
        listOf(
            "http://localhost:8080/api/v1",
            "http://192.168.29.56:8080/api/v1"
        )
    )

    /** Optional deployed backend (e.g. "https://api.example.com"). Tried first when set; local USB stays as fallback. */
    @Volatile
    var customServer: String = ""
        private set

    fun setServer(url: String) {
        val clean = url.trim().removeSuffix("/").removeSuffix("/api/v1").removeSuffix("/")
        customServer = clean
        if (clean.isNotEmpty()) activeOrigin = clean
    }

    private val BASE_URLS: List<String>
        get() = (if (customServer.isNotEmpty()) listOf("$customServer/api/v1") else emptyList()) + DEFAULT_BASE_URLS
    @Volatile
    private var activeOrigin: String = "http://localhost:8080"
    @Volatile
    var lastError: String? = null
        private set

    private fun orderedBases(): List<String> {
        val preferred = "$activeOrigin/api/v1"
        return if (BASE_URLS.contains(preferred)) {
            listOf(preferred) + BASE_URLS.filter { it != preferred }
        } else {
            BASE_URLS
        }
    }

    private fun rewriteMediaUrl(url: String): String {
        return url.replace("http://localhost:8080", activeOrigin)
    }

    private suspend fun request(path: String, method: String = "GET", body: String? = null, timeoutMs: Int = 5000): String =
        withContext(Dispatchers.IO) {
            var lastEx: Exception? = null
            for (base in orderedBases()) {
                try {
                    val conn = (URL("$base$path").openConnection() as HttpURLConnection).apply {
                        requestMethod = method
                        connectTimeout = 3000
                        readTimeout = timeoutMs
                        setRequestProperty("Content-Type", "application/json")
                        if (body != null) {
                            doOutput = true
                            outputStream.use { it.write(body.toByteArray()) }
                        }
                    }
                    val code = conn.responseCode
                    val stream = if (code in 200..299) conn.inputStream else conn.errorStream
                    val resp = stream?.bufferedReader()?.use { it.readText() } ?: ""
                    if (code in 200..299) {
                        activeOrigin = base.removeSuffix("/api/v1")
                        lastError = null
                        return@withContext resp
                    }
                    lastError = "HTTP $code from $base"
                    throw RuntimeException("HTTP $code")
                } catch (e: Exception) {
                    lastError = "${e.javaClass.simpleName}: ${e.message}"
                    lastEx = e
                }
            }
            throw (lastEx ?: RuntimeException("Network error"))
        }

    suspend fun getRecipes(): List<RecipeItem> = runCatching {
        val arr = JSONArray(request("/recipes"))
        List(arr.length()) { i ->
            val o = arr.getJSONObject(i)
            val ingArr = o.optJSONArray("ingredients") ?: JSONArray()
            val tlArr = o.optJSONArray("timeline") ?: JSONArray()
            RecipeItem(
                recipeId = o.optString("recipeId"),
                title = o.optString("title"),
                cuisine = o.optString("cuisine"),
                prepTimeMinutes = o.optInt("prepTimeMinutes", 15),
                cookTimeMinutes = o.optInt("cookTimeMinutes", 30),
                servings = o.optInt("servings", 4),
                verificationStatus = o.optString("verificationStatus", "SAVED"),
                description = o.optString("description"),
                tips = o.optJSONArray("naniTips")?.let { a -> List(a.length()) { a.optString(it) } } ?: emptyList(),
                ingredients = List(ingArr.length()) { j ->
                    val ing = ingArr.getJSONObject(j)
                    IngredientItem(
                        name = ing.optString("name"),
                        originalExpression = ing.optString("originalExpression"),
                        estimatedQuantity = ing.optDouble("estimatedQuantity", 1.0),
                        unit = ing.optString("unit"),
                        needsUserConfirmation = ing.optBoolean("needsUserConfirmation", false)
                    )
                },
                timeline = List(tlArr.length()) { k ->
                    val t = tlArr.getJSONObject(k)
                    TimelineStep(
                        stepNumber = t.optInt("stepNumber", k + 1),
                        timestampStart = t.optString("timestampStart"),
                        timestampEnd = t.optString("timestampEnd"),
                        translatedInstruction = t.optString("translatedInstruction"),
                        visualCue = t.optString("visualCue")
                    )
                }
            )
        }
    }.getOrElse { emptyList() }

    /** Free-text (typed or dictated) recipe -> structured draft {title, ingredients, steps...} via the AI worker. */
    suspend fun structureRecipe(text: String): JSONObject? = runCatching {
        JSONObject(request("/recipes/structure", "POST", JSONObject().put("text", text).toString(), timeoutMs = 90000))
    }.getOrNull()

    suspend fun createRecipe(d: NewDish): Boolean = runCatching {
        val ings = JSONArray().also { arr -> d.ingredients.filter { it.isNotBlank() }.forEach { arr.put(JSONObject().put("name", it.trim()).put("originalExpression", it.trim())) } }
        val steps = JSONArray().also { arr -> d.steps.filter { it.isNotBlank() }.forEach { arr.put(it.trim()) } }
        val body = JSONObject().put("title", d.title.trim()).put("description", d.description).put("servings", d.servings)
            .put("prepTimeMinutes", d.prepMinutes).put("cookTimeMinutes", d.cookMinutes).put("ingredients", ings).put("steps", steps)
        request("/recipes", "POST", body.toString())
        true
    }.getOrDefault(false)

    suspend fun deleteRecipe(recipeId: String): Boolean = runCatching { request("/recipes/$recipeId", "DELETE"); true }.getOrDefault(false)

    suspend fun getEditedVideos(): List<EditedVideo>? = runCatching {
        val arr = JSONArray(request("/editor/edited"))
        List(arr.length()) { i ->
            val o = arr.getJSONObject(i)
            EditedVideo(o.optString("videoId"), o.optString("title"), o.optString("createdAt"), rewriteMediaUrl(o.optString("videoUrl")))
        }
    }.getOrNull()

    suspend fun deleteEditedVideo(id: String): Boolean = runCatching { request("/editor/edited/$id", "DELETE"); true }.getOrDefault(false)

    suspend fun approveRecipe(recipeId: String) = runCatching {
        request("/recipes/$recipeId/approve", "PUT", """{"approvedBy":"usr_nani_001","publishToLibrary":true}""")
    }

    suspend fun createAndCompleteSession(dishHint: String, videoBytes: ByteArray? = null): String = runCatching {
        val created = JSONObject(request("/sessions", "POST", """{"userId":"usr_nani_001","dishHint":"$dishHint"}"""))
        val sessionId = created.optString("sessionId", "sess_987654")
        if (videoBytes != null) {
            uploadBytes(sessionId, videoBytes)
        }
        request("/sessions/$sessionId/complete", "POST", """{"durationSeconds":60}""")
        sessionId
    }.getOrElse { "sess_987654" }

    private suspend fun uploadBytes(sessionId: String, bytes: ByteArray) = withContext(Dispatchers.IO) {
        val boundary = "----NaniKitchenBoundary"
        for (base in BASE_URLS) {
            try {
                val conn = (URL("$base/sessions/$sessionId/upload").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    doOutput = true
                    connectTimeout = 3000
                    setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
                }
                DataOutputStream(conn.outputStream).use { out ->
                    out.writeBytes("--$boundary\r\n")
                    out.writeBytes("Content-Disposition: form-data; name=\"file\"; filename=\"$sessionId.mp4\"\r\n")
                    out.writeBytes("Content-Type: video/mp4\r\n\r\n")
                    out.write(bytes)
                    out.writeBytes("\r\n--$boundary--\r\n")
                }
                if (conn.responseCode in 200..299) return@withContext
            } catch (_: Exception) {}
        }
    }

    suspend fun getSeasonal(): List<SeasonalRec> = runCatching {
        val obj = JSONObject(request("/seasonal/recommendations?region=Maharashtra"))
        val arr = obj.getJSONArray("recommendations")
        List(arr.length()) { i ->
            val r = arr.getJSONObject(i)
            val stock = r.optJSONArray("ingredientsAlreadyInStock") ?: JSONArray()
            val miss = r.optJSONArray("missingIngredients") ?: JSONArray()
            SeasonalRec(
                dishName = r.optString("dishName"),
                festival = r.optString("festival"),
                reason = r.optString("reason"),
                inStock = List(stock.length()) { stock.getString(it) },
                missing = List(miss.length()) { miss.getString(it) },
                priceInr = r.optInt("suggestedSellingPriceInr", 180)
            )
        }
    }.getOrElse {
        listOf(
            SeasonalRec("Til-Gud Laddoo", "Makar Sankranti", "High regional demand in Maharashtra.", listOf("Jaggery (Gud)"), listOf("White Sesame Seeds"), 220),
            SeasonalRec("Gajar Ka Halwa", "Winter Special", "Top-selling winter dessert.", listOf("Red Carrots", "Desi Ghee"), listOf("Khoya"), 180)
        )
    }

    suspend fun getMenu(): List<MenuEntry> = runCatching {
        val arr = JSONArray(request("/kitchen/menu"))
        parseMenuList(arr)
    }.getOrElse {
        listOf(MenuEntry("Gajar Ka Halwa (250g)", 180), MenuEntry("Sarson Ka Saag & Makki Roti", 240))
    }

    suspend fun addMenuItem(name: String, priceInr: Int): List<MenuEntry> = runCatching {
        val payload = JSONObject().put("name", name).put("priceInr", priceInr).put("isWinterSpecial", true).toString()
        parseMenuList(JSONArray(request("/kitchen/menu", "POST", payload)))
    }.getOrElse { emptyList() }

    suspend fun removeMenuItem(name: String): List<MenuEntry> = runCatching {
        val encoded = java.net.URLEncoder.encode(name, "UTF-8").replace("+", "%20")
        parseMenuList(JSONArray(request("/kitchen/menu/$encoded", "DELETE")))
    }.getOrElse { emptyList() }

    private fun parseMenuList(arr: JSONArray): List<MenuEntry> = List(arr.length()) { i ->
        val m = arr.getJSONObject(i)
        MenuEntry(m.optString("name"), m.optInt("priceInr", 180))
    }

    suspend fun getInventory(): List<StockEntry> = runCatching {
        val arr = JSONArray(request("/kitchen/inventory"))
        List(arr.length()) { i ->
            val s = arr.getJSONObject(i)
            StockEntry(s.optString("name"), s.optDouble("available", 1.0), s.optString("unit"), s.optBoolean("lowStock", false))
        }
    }.getOrElse {
        listOf(
            StockEntry("Red Carrots", 2.0, "kg", true),
            StockEntry("Desi Ghee", 1.5, "kg", false),
            StockEntry("Jaggery (Gud)", 3.0, "kg", false),
            StockEntry("White Sesame Seeds", 0.2, "kg", true)
        )
    }

    suspend fun getChatHistory(): List<ChatMsg> = runCatching {
        val arr = JSONArray(request("/kitchen/advisor/history?kitchenId=kit_01"))
        List(arr.length()) { i ->
            val o = arr.getJSONObject(i)
            ChatMsg(isUser = o.optString("sender") == "user", text = o.optString("text"))
        }
    }.getOrElse {
        listOf(ChatMsg(false, "Namaste Nani! Ask me anything about your winter menu, stock, or festival specials."))
    }

    suspend fun clearChatHistory(): List<ChatMsg> = runCatching {
        request("/kitchen/advisor/history?kitchenId=kit_01", "DELETE")
        listOf(ChatMsg(false, "Namaste Nani! Fresh conversation started. How can I help your kitchen today?"))
    }.getOrElse {
        listOf(ChatMsg(false, "Namaste Nani! Fresh conversation started."))
    }

    suspend fun advisorChat(query: String): Pair<String, List<String>> = runCatching {
        val payload = JSONObject()
            .put("kitchenId", "kit_01")
            .put("query", query)
            .toString()
        val obj = JSONObject(request("/kitchen/advisor/chat", "POST", payload, timeoutMs = 28000))
        val sugArr = obj.optJSONArray("suggestions") ?: JSONArray()
        val sugs = List(sugArr.length()) { sugArr.getString(it) }
        obj.optString("reply") to sugs
    }.getOrElse {
        "You have Jaggery, Carrots, and Ghee in stock! You can make Gajar Ka Halwa today and restock White Sesame Seeds for Makar Sankranti." to
            listOf("Check low stock", "Christmas menu ideas", "What can I cook today?")
    }

    suspend fun getEditorClips(): List<EditorClip> = runCatching {
        val arr = JSONArray(request("/editor/clips"))
        List(arr.length()) { i ->
            val o = arr.getJSONObject(i)
            EditorClip(
                clipId = o.optString("clipId"),
                title = o.optString("title"),
                filename = o.optString("filename"),
                source = o.optString("source"),
                videoUrl = rewriteMediaUrl(o.optString("videoUrl"))
            )
        }
    }.getOrElse { emptyList() }

    suspend fun uploadEditorClip(bytes: ByteArray, title: String, source: String): EditorClip? = withContext(Dispatchers.IO) {
        val boundary = "----NaniEditorBoundary"
        for (base in orderedBases()) {
            try {
                val conn = (URL("$base/editor/clips/upload").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    doOutput = true
                    connectTimeout = 5000
                    readTimeout = 60000
                    setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
                }
                DataOutputStream(conn.outputStream).use { out ->
                    out.writeBytes("--$boundary\r\nContent-Disposition: form-data; name=\"title\"\r\n\r\n$title\r\n")
                    out.writeBytes("--$boundary\r\nContent-Disposition: form-data; name=\"source\"\r\n\r\n$source\r\n")
                    out.writeBytes("--$boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip_${System.currentTimeMillis()}.mp4\"\r\nContent-Type: video/mp4\r\n\r\n")
                    out.write(bytes)
                    out.writeBytes("\r\n--$boundary--\r\n")
                }
                val code = conn.responseCode
                if (code in 200..299) {
                    activeOrigin = base.removeSuffix("/api/v1")
                    lastError = null
                    val o = JSONObject(conn.inputStream.bufferedReader().readText())
                    return@withContext EditorClip(
                        clipId = o.optString("clipId"),
                        title = o.optString("title"),
                        filename = o.optString("filename"),
                        source = o.optString("source"),
                        videoUrl = rewriteMediaUrl(o.optString("videoUrl"))
                    )
                }
                lastError = "Upload HTTP $code"
            } catch (e: Exception) {
                lastError = "${e.javaClass.simpleName}: ${e.message}"
            }
        }
        null
    }

    private fun parseEditorConfig(obj: JSONObject?): EditorConfig {
        if (obj == null) return EditorConfig()
        return EditorConfig(
            stylePreset = obj.optString("stylePreset", ""),
            captionStyle = obj.optString("captionStyle", "auto"),
            captionAnimation = obj.optString("captionAnimation", "auto"),
            captionColor = obj.optString("captionColor", ""),
            captionHighlightColor = obj.optString("captionHighlightColor", ""),
            captionBgColor = obj.optString("captionBgColor", ""),
            captionFontSize = obj.optString("captionFontSize", "medium"),
            captionPosition = obj.optString("captionPosition", "bottom"),
            musicTrack = obj.optString("musicTrack", "auto"),
            colorLook = obj.optString("colorLook", "auto"),
            transition = obj.optString("transition", "auto"),
            clipDuration = obj.optDouble("clipDuration", 3.0),
            speed = obj.optDouble("speed", 1.0),
            showStepBadges = obj.optBoolean("showStepBadges", true),
            showOutro = obj.optBoolean("showOutro", true),
            smartSequence = obj.optBoolean("smartSequence", true),
            editMode = obj.optString("editMode", "full_story"),
            addCaptions = obj.optBoolean("addCaptions", true),
            format = obj.optString("format", "VERTICAL_9_16"),
            title = obj.optString("title", "Nani's Kitchen Special"),
            extraJson = JSONObject().also { ex ->
                for (k in listOf("captionFont", "titleFont", "vfxLevel", "particles", "hookHeadline", "ctaText", "stickers", "jumpCuts", "targetDurationSec", "language", "catchLevel")) {
                    if (obj.has(k) && !obj.isNull(k)) ex.put(k, obj.get(k))
                }
            }.toString()
        )
    }

    private fun configToJson(cfg: EditorConfig): JSONObject = JSONObject()
        .put("stylePreset", cfg.stylePreset)
        .put("captionStyle", cfg.captionStyle)
        .put("captionAnimation", cfg.captionAnimation)
        .put("captionColor", cfg.captionColor)
        .put("captionHighlightColor", cfg.captionHighlightColor)
        .put("captionBgColor", cfg.captionBgColor)
        .put("captionFontSize", cfg.captionFontSize)
        .put("captionPosition", cfg.captionPosition)
        .put("musicTrack", cfg.musicTrack)
        .put("colorLook", cfg.colorLook)
        .put("transition", cfg.transition)
        .put("clipDuration", cfg.clipDuration)
        .put("speed", cfg.speed)
        .put("showStepBadges", cfg.showStepBadges)
        .put("showOutro", cfg.showOutro)
        .put("smartSequence", cfg.smartSequence)
        .put("editMode", cfg.editMode)
        .put("addCaptions", cfg.addCaptions)
        .put("format", cfg.format)
        .put("title", cfg.title)
        .also { j -> runCatching { JSONObject(cfg.extraJson).let { ex -> ex.keys().forEach { k -> j.put(k, ex.get(k)) } } } }

    private fun parseEditorResult(o: JSONObject): EditorResult {
        val segArr = o.optJSONArray("aiSegments") ?: JSONArray()
        val segs = List(segArr.length()) { i ->
            val s = segArr.getJSONObject(i)
            AiSegmentInfo(
                clipName = s.optString("clipName"),
                startSec = s.optDouble("startSec"),
                endSec = s.optDouble("endSec"),
                motionScore = s.optDouble("motionScore"),
                caption = s.optString("caption"),
                role = s.optString("role", "")
            )
        }
        val qaObj = o.optJSONObject("qaReport")
        val planObj = o.optJSONObject("editingPlan")
        val svObj = o.optJSONObject("storyVerification")
        val trArr = o.optJSONArray("transcripts") ?: JSONArray()
        val trText = if (trArr.length() > 0) {
            val first = trArr.getJSONObject(0)
            "Transcript (${first.optString("engine")}): ${first.optString("fullText")}"
        } else ""
        return EditorResult(
            status = o.optString("status"),
            format = o.optString("format"),
            clipCount = o.optInt("clipCount"),
            editedVideoUrl = rewriteMediaUrl(o.optString("editedVideoUrl")),
            segments = segs,
            styleApplied = o.optString("styleApplied", ""),
            appliedConfig = o.optJSONObject("appliedConfig")?.let { parseEditorConfig(it) },
            qaPassed = if (qaObj != null && qaObj.has("qaPassed")) qaObj.optBoolean("qaPassed") else null,
            plannerSource = planObj?.optString("plannerSource", "") ?: "",
            durationReason = planObj?.optString("durationReason", "") ?: "",
            totalDurationSec = if (qaObj != null && qaObj.has("totalDurationSec")) qaObj.optDouble("totalDurationSec") else null,
            transcriptSummary = trText,
            storyCoherenceScore = if (svObj != null && svObj.has("coherenceScore")) svObj.optInt("coherenceScore") else null,
            storyClarityScore = if (svObj != null && svObj.has("clarityScore")) svObj.optInt("clarityScore") else null,
            storyEmotionScore = if (svObj != null && svObj.has("emotionScore")) svObj.optInt("emotionScore") else null,
            storyLogLine = svObj?.optString("storyLogLine", "") ?: "",
            storyVerified = if (svObj != null && svObj.has("criticPassed")) svObj.optBoolean("criticPassed") else null,
            storyVisualScore = if (svObj != null && svObj.has("visualCompletenessScore")) svObj.optInt("visualCompletenessScore") else null
        )
    }

    suspend fun mergeEditClips(
        clipIds: List<String>,
        config: EditorConfig,
        customCaptions: List<String> = emptyList(),
        prompt: String = ""
    ): EditorResult? =
        withContext(Dispatchers.IO) {
            val payload = configToJson(config)
                .put("clipIds", JSONArray(clipIds))
                .put("customCaptions", JSONArray(customCaptions))
                .put("prompt", prompt)
                .toString()
            for (base in orderedBases()) {
                var sent = false
                try {
                    val conn = (URL("$base/editor/merge-edit").openConnection() as HttpURLConnection).apply {
                        requestMethod = "POST"
                        doOutput = true
                        connectTimeout = 5000
                        readTimeout = 1200000   // renders take 5-10 min; must outlast the backend job
                        setRequestProperty("Content-Type", "application/json")
                        outputStream.use { it.write(payload.toByteArray()) }
                        sent = true
                    }
                    val code = conn.responseCode
                    if (code in 200..299) {
                        activeOrigin = base.removeSuffix("/api/v1")
                        lastError = null
                        val o = JSONObject(conn.inputStream.bufferedReader().readText())
                        return@withContext parseEditorResult(o)
                    }
                    val errText = conn.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
                    lastError = "Server HTTP $code (${base.removeSuffix("/api/v1")}): " + (runCatching { JSONObject(errText).optString("error") }.getOrNull()?.takeIf { it.isNotBlank() } ?: errText).take(220)
                    // That server answered: do not resend the edit to another server, whose clip ids mean different clips.
                    return@withContext null
                } catch (e: java.net.SocketTimeoutException) {
                    if (!sent) { lastError = "Connect timeout: ${e.message}"; continue }  // never reached the server: try next base
                    // Server accepted the job but is still rendering. Do NOT re-POST to another base URL:
                    // that would start a duplicate render.
                    lastError = "Timed out waiting for the edit to finish"
                    return@withContext null
                } catch (e: Exception) {
                    lastError = "${e.javaClass.simpleName}: ${e.message}"
                    if (sent) return@withContext null   // the server got the job: never resend it elsewhere
                }
            }
            null
        }

    suspend fun editorAiCommand(
        command: String,
        clipIds: List<String>,
        currentConfig: EditorConfig,
        customCaptions: List<String> = emptyList()
    ): EditorAiCommandResult? =
        withContext(Dispatchers.IO) {
            val payload = JSONObject()
                .put("command", command)
                .put("clipIds", JSONArray(clipIds))
                .put("customCaptions", JSONArray(customCaptions))
                .put("currentConfig", configToJson(currentConfig))
                .toString()
            for (base in orderedBases()) {
                var sent = false
                try {
                    val conn = (URL("$base/editor/ai-command").openConnection() as HttpURLConnection).apply {
                        requestMethod = "POST"
                        doOutput = true
                        connectTimeout = 5000
                        readTimeout = 1200000   // renders take 5-10 min; must outlast the backend job
                        setRequestProperty("Content-Type", "application/json")
                        outputStream.use { it.write(payload.toByteArray()) }
                        sent = true
                    }
                    val code = conn.responseCode
                    if (code in 200..299) {
                        activeOrigin = base.removeSuffix("/api/v1")
                        lastError = null
                        val o = JSONObject(conn.inputStream.bufferedReader().readText())
                        val scArr = o.optJSONArray("selectedClipIds") ?: JSONArray()
                        val scList = List(scArr.length()) { scArr.optString(it) }
                        val editedObj = o.optJSONObject("editedResult")
                        return@withContext EditorAiCommandResult(
                            reply = o.optString("reply", "Done, Nani!"),
                            appliedConfig = parseEditorConfig(o.optJSONObject("appliedConfig")),
                            selectedClipIds = scList,
                            editedResult = editedObj?.let { parseEditorResult(it) }
                        )
                    }
                    val errText = conn.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
                    lastError = "Server HTTP $code (${base.removeSuffix("/api/v1")}): " + (runCatching { JSONObject(errText).optString("error") }.getOrNull()?.takeIf { it.isNotBlank() } ?: errText).take(220)
                    // That server answered: do not resend the edit to another server, whose clip ids mean different clips.
                    return@withContext null
                } catch (e: java.net.SocketTimeoutException) {
                    if (!sent) { lastError = "Connect timeout: ${e.message}"; continue }  // never reached the server: try next base
                    // Server accepted the job but is still rendering. Do NOT re-POST to another base URL:
                    // that would start a duplicate render.
                    lastError = "Timed out waiting for the edit to finish"
                    return@withContext null
                } catch (e: Exception) {
                    lastError = "${e.javaClass.simpleName}: ${e.message}"
                    if (sent) return@withContext null   // the server got the job: never resend it elsewhere
                }
            }
            null
        }

    suspend fun getEditorChatHistory(): List<ChatMsg> = runCatching {
        val arr = JSONArray(request("/editor/ai-history"))
        List(arr.length()) { i ->
            val o = arr.getJSONObject(i)
            ChatMsg(isUser = o.optString("sender") == "user", text = o.optString("text"))
        }
    }.getOrElse { emptyList() }

    suspend fun clearEditorChatHistory(): List<ChatMsg> = runCatching {
        request("/editor/ai-history", "DELETE")
        listOf(ChatMsg(false, "Namaste Nani! Fresh Video Editor session started. Tell me what video look you want or ask for suggestions!"))
    }.getOrElse { emptyList() }

    fun readBytes(inputStream: InputStream?): ByteArray? {
        if (inputStream == null) return null
        val buf = ByteArrayOutputStream()
        inputStream.use { it.copyTo(buf) }
        return buf.toByteArray()
    }

    private fun defaultRecipes() = listOf(
        RecipeItem(
            recipeId = "rec_gajar_01",
            title = "Traditional Winter Gajar Ka Halwa",
            cuisine = "North Indian / Punjabi",
            prepTimeMinutes = 15,
            cookTimeMinutes = 45,
            servings = 6,
            verificationStatus = "PENDING_USER_APPROVAL",
            ingredients = listOf(
                IngredientItem("Red Carrots (Gajar)", "1 kilo gajar", 1.0, "kg", false),
                IngredientItem("Desi Ghee", "thoda sa ghee", 3.0, "tbsp", true),
                IngredientItem("Full Cream Milk", "aadha litre doodh", 500.0, "ml", false)
            ),
            timeline = listOf(
                TimelineStep(1, "00:35", "01:10", "First, add some ghee to the pan.", "Ghee melts and begins to shimmer"),
                TimelineStep(2, "01:12", "03:40", "Add grated carrots and cook until colour deepens.", "Carrots soften and turn deep glossy red")
            )
        ),
        RecipeItem(
            recipeId = "rec_tilgud_02",
            title = "Makar Sankranti Til-Gud Laddoo",
            cuisine = "Maharashtrian",
            prepTimeMinutes = 10,
            cookTimeMinutes = 20,
            servings = 12,
            verificationStatus = "APPROVED",
            ingredients = listOf(
                IngredientItem("White Sesame Seeds", "1 katori til", 200.0, "g", false),
                IngredientItem("Jaggery (Gud)", "1 katori gud", 200.0, "g", false)
            ),
            timeline = listOf(
                TimelineStep(1, "00:20", "02:15", "Dry roast sesame seeds on low flame.", "Seeds turn light golden and pop")
            )
        )
    )

    // ================================================================ Nani hardware (camera + mic)

    /** Like request() but returns (httpCode, body) so 409 explanations from the backend reach the UI. */
    private suspend fun hwCall(path: String, method: String = "GET", body: String? = null, timeoutMs: Int = 8000): Pair<Int, String> =
        withContext(Dispatchers.IO) {
            var last: Pair<Int, String> = 0 to """{"error":"Backend not reachable"}"""
            for (base in orderedBases()) {
                try {
                    val conn = (URL("$base$path").openConnection() as HttpURLConnection).apply {
                        requestMethod = method
                        connectTimeout = 3000
                        readTimeout = timeoutMs
                        setRequestProperty("Content-Type", "application/json")
                        if (body != null) {
                            doOutput = true
                            outputStream.use { it.write(body.toByteArray()) }
                        }
                    }
                    val code = conn.responseCode
                    val txt = (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
                    activeOrigin = base.removeSuffix("/api/v1")
                    return@withContext code to txt
                } catch (e: Exception) {
                    last = 0 to JSONObject().put("error", "Backend not reachable (${e.javaClass.simpleName})").toString()
                }
            }
            last
        }

    private fun errorOf(body: String): String = runCatching { JSONObject(body).optString("error") }.getOrDefault("").ifBlank { "Something went wrong" }

    suspend fun getHardwareStatus(): HardwareStatus {
        val (code, body) = hwCall("/hardware/status", timeoutMs = 4000)
        if (code !in 200..299) return HardwareStatus(reachable = false, micError = errorOf(body))
        return runCatching {
            val o = JSONObject(body)
            val mic = o.optJSONObject("mic") ?: JSONObject()
            val cam = o.optJSONObject("camera") ?: JSONObject()
            val modesArr = o.optJSONArray("modes") ?: JSONArray()
            val logsArr = mic.optJSONArray("logs") ?: JSONArray()
            HardwareStatus(
                reachable = true,
                transport = o.optString("transport", "usb"),
                hubOnline = o.optBoolean("hubOnline"),
                micReady = o.optBoolean("micReady"),
                cameraReady = o.optBoolean("cameraReady"),
                micPort = mic.optString("port", ""),
                micInfo = mic.optString("info", ""),
                micSimulated = mic.optBoolean("simulated"),
                micLevelDbfs = mic.optDouble("levelDbfs", -120.0),
                micPeakDbfs = mic.optDouble("peakDbfs", -120.0),
                micClipping = mic.optBoolean("clipping"),
                micLostPackets = mic.optInt("lostPackets", 0),
                micError = mic.optString("error", ""),
                cameraError = cam.optString("error", ""),
                cameraPort = cam.optString("port", "").let { if (it == "null") "" else it },
                cameraInfo = cam.optString("info", ""),
                cameraFps = cam.optDouble("fps", 0.0),
                cameraSize = cam.optString("size", ""),
                cameraRotation = cam.optInt("rotation", 0),
                cameraFlash = cam.optBoolean("flash", false),
                cameraLogs = (cam.optJSONArray("logs") ?: JSONArray()).let { a -> List(a.length()) { a.optString(it) } },
                micLogs = List(logsArr.length()) { logsArr.optString(it) },
                wifiDevices = (o.optJSONArray("wifiDevices") ?: JSONArray()).length(),
                modes = List(modesArr.length()) { i ->
                    val m = modesArr.getJSONObject(i)
                    RecordingModeInfo(m.optString("id"), m.optString("label"), m.optBoolean("available"), m.optString("reason"))
                }
            )
        }.getOrElse { HardwareStatus(reachable = false, micError = "Bad status response") }
    }

    suspend fun startHardwareHub(): Boolean = hwCall("/hardware/hub/start", "POST", "{}", 10000).first in 200..299

    suspend fun connectHardwareMic(port: String = ""): Boolean =
        hwCall("/hardware/mic/connect", "POST", JSONObject().apply { if (port.isNotBlank()) put("port", port) }.toString(), 10000).first in 200..299

    suspend fun setHardwareMicGain(level: Int): Boolean =
        hwCall("/hardware/mic/gain", "POST", """{"level":$level}""").first in 200..299

    suspend fun runHardwareMicCheck(): Boolean = hwCall("/hardware/mic/diag", "POST", "{}").first in 200..299

    suspend fun startMicTest(): HwSessionStart {
        val (code, body) = hwCall("/hardware/mic/test/start", "POST", "{}")
        return if (code in 200..299) HwSessionStart(JSONObject(body).optString("sessionId"), null) else HwSessionStart(null, errorOf(body))
    }

    suspend fun stopMicTest(sessionId: String): MicTestResult {
        val (code, body) = hwCall("/hardware/mic/test/$sessionId/stop", "POST", "{}", 180000)
        if (code !in 200..299) return MicTestResult("", 0.0, -120.0, -120.0, 0, errorOf(body))
        val o = JSONObject(body)
        val a = o.optJSONObject("audio") ?: JSONObject()
        return MicTestResult(
            audioUrl = rewriteMediaUrl(o.optString("audioUrl", "")),
            durationSec = a.optDouble("durationSec", 0.0),
            rmsDbfs = a.optDouble("rmsDbfs", -120.0),
            peakDbfs = a.optDouble("peakDbfs", -120.0),
            lostPackets = a.optInt("lostPackets", 0),
            error = if (o.optString("audioUrl").isBlank()) errorOf(body) else ""
        )
    }

    suspend fun startHardwareSession(mode: String, dishHint: String): HwSessionStart {
        val (code, body) = hwCall("/hardware/sessions", "POST",
            JSONObject().put("mode", mode).put("dishHint", dishHint).toString(), 10000)
        return if (code in 200..299) HwSessionStart(JSONObject(body).optString("sessionId"), null) else HwSessionStart(null, errorOf(body))
    }

    /** Stops the hardware side. For mode 3 the finished clip comes back here. Returns (clip, errorOrNull). */
    suspend fun stopHardwareSession(sessionId: String): Pair<EditorClip?, String?> {
        val (code, body) = hwCall("/hardware/sessions/$sessionId/stop", "POST", "{}", 240000)
        if (code !in 200..299) return null to errorOf(body)
        val o = JSONObject(body)
        val c = o.optJSONObject("clip")
        val err = o.optString("videoError").ifBlank { o.optString("error") }.ifBlank { null }
        return (c?.let { parseClip(it) }) to err
    }

    suspend fun cancelHardwareSession(sessionId: String) {
        hwCall("/hardware/sessions/$sessionId", "DELETE")
    }

    /** Mode 2: uploads the phone's video; the backend replaces its audio with the synced hardware mic audio. */
    suspend fun uploadHardwareSessionVideo(sessionId: String, bytes: ByteArray, title: String): Pair<EditorClip?, String?> = withContext(Dispatchers.IO) {
        val boundary = "----NaniHwBoundary"
        for (base in orderedBases()) {
            try {
                val conn = (URL("$base/hardware/sessions/$sessionId/video").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    doOutput = true
                    connectTimeout = 5000
                    readTimeout = 300000
                    setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
                }
                DataOutputStream(conn.outputStream).use { out ->
                    out.writeBytes("--$boundary\r\nContent-Disposition: form-data; name=\"title\"\r\n\r\n")
                    out.write(title.toByteArray())
                    out.writeBytes("\r\n--$boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"phone_${System.currentTimeMillis()}.mp4\"\r\nContent-Type: video/mp4\r\n\r\n")
                    out.write(bytes)
                    out.writeBytes("\r\n--$boundary--\r\n")
                }
                val code = conn.responseCode
                val txt = (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
                if (code in 200..299) {
                    activeOrigin = base.removeSuffix("/api/v1")
                    val o = JSONObject(txt)
                    return@withContext (o.optJSONObject("clip")?.let { parseClip(it) }) to o.optString("warning").ifBlank { null }
                }
                return@withContext null to errorOf(txt)
            } catch (_: Exception) {}
        }
        null to "Backend not reachable"
    }

    /** Latest JPEG from the Nani camera (for the live preview), or null. */
    suspend fun getCameraSnapshot(): ByteArray? = withContext(Dispatchers.IO) {
        for (base in orderedBases()) {
            try {
                val conn = (URL("$base/hardware/camera/snapshot").openConnection() as HttpURLConnection).apply {
                    connectTimeout = 2000; readTimeout = 3000; useCaches = false
                }
                if (conn.responseCode == 200) return@withContext conn.inputStream.use { it.readBytes() }
                return@withContext null
            } catch (_: Exception) {}
        }
        null
    }

    /** e.g. cameraControl(JSONObject().put("flash", true)) / ("rotation", 90) / ("quality", 3) / ("size", 1) */
    suspend fun cameraControl(body: JSONObject): Boolean = hwCall("/hardware/camera/control", "POST", body.toString()).first in 200..299

    suspend fun connectHardwareCamera(port: String = ""): Boolean =
        hwCall("/hardware/camera/connect", "POST", JSONObject().apply { if (port.isNotBlank()) put("port", port) }.toString(), 10000).first in 200..299

    /** Mode 4: uploads the phone-mic audio; the backend lays it under the Nani camera video. */
    suspend fun uploadHardwareSessionAudio(sessionId: String, bytes: ByteArray, leadMs: Long, title: String): Pair<EditorClip?, String?> = withContext(Dispatchers.IO) {
        val boundary = "----NaniHwAudio"
        for (base in orderedBases()) {
            try {
                val conn = (URL("$base/hardware/sessions/$sessionId/audio").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"; doOutput = true; connectTimeout = 5000; readTimeout = 300000
                    setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
                }
                DataOutputStream(conn.outputStream).use { out ->
                    out.writeBytes("--$boundary\r\nContent-Disposition: form-data; name=\"leadMs\"\r\n\r\n$leadMs\r\n")
                    out.writeBytes("--$boundary\r\nContent-Disposition: form-data; name=\"title\"\r\n\r\n")
                    out.write(title.toByteArray())
                    out.writeBytes("\r\n--$boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"phone_audio.m4a\"\r\nContent-Type: audio/mp4\r\n\r\n")
                    out.write(bytes)
                    out.writeBytes("\r\n--$boundary--\r\n")
                }
                val code = conn.responseCode
                val txt = (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
                if (code in 200..299) {
                    activeOrigin = base.removeSuffix("/api/v1")
                    val o = JSONObject(txt)
                    return@withContext (o.optJSONObject("clip")?.let { parseClip(it) }) to o.optString("warning").ifBlank { null }
                }
                return@withContext null to errorOf(txt)
            } catch (_: Exception) {}
        }
        null to "Backend not reachable"
    }

    private fun parseClip(o: JSONObject) = EditorClip(
        clipId = o.optString("clipId"),
        title = o.optString("title"),
        filename = o.optString("filename"),
        source = o.optString("source"),
        videoUrl = rewriteMediaUrl(o.optString("videoUrl"))
    )
}
