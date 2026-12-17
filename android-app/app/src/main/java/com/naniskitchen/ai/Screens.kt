package com.naniskitchen.ai

import android.net.Uri
import android.widget.MediaController
import android.widget.VideoView
import androidx.compose.animation.core.*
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
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.delay

val CreamBg = Color(0xFFFFFBF5)
val Charcoal = Color(0xFF1E293B)
val Terracotta = Color(0xFFEA580C)
val Saffron = Color(0xFFD97706)
val AmberLight = Color(0xFFFEF3C7)
val AmberBorder = Color(0xFFFDE68A)
val Emerald = Color(0xFF059669)
val SlateMuted = Color(0xFF475569)

// Screen 1: Welcome & Onboarding
@Composable
fun WelcomeScreen(onComplete: (String, String, String, String) -> Unit) {
    var kitchenName by remember { mutableStateOf("Nani's Kitchen") }
    var location by remember { mutableStateOf("Pune, Maharashtra") }
    var cuisine by remember { mutableStateOf("North Indian & Maharashtrian") }
    var language by remember { mutableStateOf("Hindi + English") }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(CreamBg)
            .verticalScroll(rememberScrollState())
            .padding(24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        Spacer(Modifier.height(20.dp))
        Box(
            modifier = Modifier
                .size(88.dp)
                .clip(RoundedCornerShape(28.dp))
                .background(Brush.linearGradient(listOf(Terracotta, Saffron))),
            contentAlignment = Alignment.Center
        ) {
            Icon(Icons.Rounded.Restaurant, contentDescription = null, tint = Color.White, modifier = Modifier.size(46.dp))
        }
        Text("Nani's Kitchen AI", fontSize = 30.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
        Text("Record → Understand → Create → Preserve → Grow", fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Saffron)

        Card(
            colors = CardDefaults.cardColors(containerColor = Color.White),
            shape = RoundedCornerShape(24.dp),
            border = BorderStroke(1.dp, AmberBorder),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Quick Kitchen Setup", fontSize = 20.sp, fontWeight = FontWeight.Bold, color = Charcoal)
                OutlinedTextField(value = kitchenName, onValueChange = { kitchenName = it }, label = { Text("Kitchen Name") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = location, onValueChange = { location = it }, label = { Text("City / Region") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = cuisine, onValueChange = { cuisine = it }, label = { Text("Primary Cuisine") }, modifier = Modifier.fillMaxWidth())
                Text("Preferred Language", fontSize = 15.sp, fontWeight = FontWeight.Bold, color = SlateMuted)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("Hindi + English", "Marathi", "English").forEach { lang ->
                        FilterChip(
                            selected = language == lang,
                            onClick = { language = lang },
                            label = { Text(lang, fontWeight = FontWeight.Bold) }
                        )
                    }
                }
            }
        }

        Button(
            onClick = { onComplete(kitchenName, location, cuisine, language) },
            colors = ButtonDefaults.buttonColors(containerColor = Terracotta),
            shape = RoundedCornerShape(20.dp),
            modifier = Modifier.fillMaxWidth().height(60.dp)
        ) {
            Icon(Icons.Rounded.AutoAwesome, null)
            Spacer(Modifier.width(8.dp))
            Text("Enter Nani's Kitchen", fontSize = 19.sp, fontWeight = FontWeight.Bold)
        }
    }
}

// Screen 2: Home Dashboard
@Composable
fun HomeScreen(
    location: String,
    recipesCount: Int,
    videosCount: Int,
    lowStockCount: Int,
    onNavigate: (String) -> Unit,
    onOpenAI: () -> Unit
) {
    val pulse = rememberInfiniteTransition(label = "pulse")
    val scale by pulse.animateFloat(
        initialValue = 1f,
        targetValue = 1.02f,
        animationSpec = infiniteRepeatable(tween(1400), RepeatMode.Reverse),
        label = "scale"
    )

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxWidth()) {
            Card(
                Modifier.weight(1f),
                colors = CardDefaults.cardColors(containerColor = Color.White),
                shape = RoundedCornerShape(22.dp),
                border = BorderStroke(1.dp, AmberBorder)
            ) {
                Column(Modifier.padding(16.dp).fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("$recipesCount", fontSize = 28.sp, fontWeight = FontWeight.ExtraBold, color = Terracotta)
                    Text("Saved Recipes", fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = SlateMuted)
                }
            }
            Card(
                Modifier.weight(1f),
                colors = CardDefaults.cardColors(containerColor = Color.White),
                shape = RoundedCornerShape(22.dp),
                border = BorderStroke(1.dp, AmberBorder)
            ) {
                Column(Modifier.padding(16.dp).fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("$videosCount", fontSize = 28.sp, fontWeight = FontWeight.ExtraBold, color = Terracotta)
                    Text("Videos Created", fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = SlateMuted)
                }
            }
        }

        if (lowStockCount > 0) {
            Card(
                onClick = onOpenAI,
                colors = CardDefaults.cardColors(containerColor = AmberLight),
                shape = RoundedCornerShape(18.dp),
                border = BorderStroke(1.dp, Color(0xFFFCD34D)),
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Icon(Icons.Rounded.Warning, null, tint = Color(0xFFB45309))
                    Text("$lowStockCount ingredients running low. Tap to ask AI.", Modifier.weight(1f), fontWeight = FontWeight.Bold, color = Color(0xFF92400E))
                    Icon(Icons.Rounded.ChevronRight, null, tint = Color(0xFFB45309))
                }
            }
        }

        Box(
            modifier = Modifier
                .fillMaxWidth()
                .scale(scale)
                .clip(RoundedCornerShape(28.dp))
                .background(Brush.linearGradient(listOf(Terracotta, Saffron)))
                .clickable { onNavigate("create") }
                .padding(26.dp),
            contentAlignment = Alignment.Center
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Box(
                    Modifier.size(64.dp).clip(CircleShape).background(Color.White.copy(alpha = 0.2f)),
                    contentAlignment = Alignment.Center
                ) {
                    Icon(Icons.Rounded.Videocam, null, tint = Color.White, modifier = Modifier.size(36.dp))
                }
                Text("Start Cooking", fontSize = 24.sp, fontWeight = FontWeight.ExtraBold, color = Color.White)
                Text("Record with phone camera or pendant", fontSize = 15.sp, color = Color(0xFFFFEDD5))
            }
        }

        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
            QuickTile("Ask AI", Icons.Rounded.AutoAwesome, Terracotta, Modifier.weight(1f), onOpenAI)
            QuickTile("Kitchen", Icons.Rounded.Storefront, Color(0xFF0284C7), Modifier.weight(1f)) { onNavigate("kitchen") }
            QuickTile("Recordings", Icons.Rounded.Movie, Emerald, Modifier.weight(1f)) { onNavigate("recordings") }
        }

        Card(
            onClick = { onNavigate("library") },
            colors = CardDefaults.cardColors(containerColor = Color.White),
            shape = RoundedCornerShape(22.dp),
            border = BorderStroke(1.dp, AmberBorder),
            modifier = Modifier.fillMaxWidth()
        ) {
            Row(Modifier.padding(18.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                Column(Modifier.weight(1f)) {
                    Text("Video Library", fontSize = 18.sp, fontWeight = FontWeight.Bold, color = Charcoal)
                    Text("Watch your AI-edited reels", fontSize = 14.sp, color = SlateMuted)
                }
                Icon(Icons.Rounded.ChevronRight, null, tint = Terracotta)
            }
        }
        Spacer(Modifier.height(80.dp))
    }
}

@Composable
fun QuickTile(label: String, icon: androidx.compose.ui.graphics.vector.ImageVector, tint: Color, modifier: Modifier, onClick: () -> Unit) {
    Card(
        onClick = onClick,
        modifier = modifier,
        colors = CardDefaults.cardColors(containerColor = Color.White),
        shape = RoundedCornerShape(20.dp),
        border = BorderStroke(1.dp, AmberBorder)
    ) {
        Column(Modifier.padding(14.dp).fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Icon(icon, null, tint = tint, modifier = Modifier.size(28.dp))
            Text(label, fontSize = 14.sp, fontWeight = FontWeight.Bold, color = Charcoal)
        }
    }
}

// Screen 3: Smart Cooking Capture (real phone camera + recordings shortcut)
@Composable
fun CaptureScreen(
    onLaunchCamera: (String) -> Unit,
    onOpenRecordings: () -> Unit
) {
    var dishHint by remember { mutableStateOf("") }
    var usePendant by remember { mutableStateOf(false) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        Text("Smart Cooking Capture", fontSize = 24.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)

        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(210.dp)
                .clip(RoundedCornerShape(24.dp))
                .background(Charcoal),
            contentAlignment = Alignment.Center
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Icon(Icons.Rounded.Videocam, null, tint = Color(0xFF94A3B8), modifier = Modifier.size(56.dp))
                Text("Hands-Free Phone Camera Ready", color = Color.White, fontSize = 17.sp, fontWeight = FontWeight.Bold)
                Text("Audio + Video synced for AI Reel editing", color = Color(0xFFCBD5E1), fontSize = 14.sp)
            }
        }

        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
            Card(Modifier.weight(1f), colors = CardDefaults.cardColors(containerColor = Color.White), border = BorderStroke(1.dp, AmberBorder)) {
                Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
                    Icon(Icons.Rounded.Mic, null, tint = Emerald, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Audio Ready", fontWeight = FontWeight.Bold, fontSize = 14.sp)
                }
            }
            Card(onClick = { usePendant = !usePendant }, Modifier.weight(1f), colors = CardDefaults.cardColors(containerColor = Color.White), border = BorderStroke(1.dp, AmberBorder)) {
                Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
                    Icon(Icons.Rounded.Bluetooth, null, tint = if (usePendant) Terracotta else SlateMuted, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(if (usePendant) "Pendant Paired" else "Phone Camera", fontWeight = FontWeight.Bold, fontSize = 14.sp)
                }
            }
        }

        OutlinedTextField(
            value = dishHint,
            onValueChange = { dishHint = it },
            label = { Text("Dish Name (optional, e.g. Gajar Ka Halwa)") },
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp)
        )

        Button(
            onClick = { onLaunchCamera(dishHint.ifBlank { "Winter Cooking Session" }) },
            colors = ButtonDefaults.buttonColors(containerColor = Terracotta),
            shape = RoundedCornerShape(22.dp),
            modifier = Modifier.fillMaxWidth().height(64.dp)
        ) {
            Icon(Icons.Rounded.FiberManualRecord, null)
            Spacer(Modifier.width(8.dp))
            Text("Start Phone Camera Recording", fontSize = 18.sp, fontWeight = FontWeight.Bold)
        }

        OutlinedButton(
            onClick = onOpenRecordings,
            shape = RoundedCornerShape(20.dp),
            border = BorderStroke(1.5.dp, Saffron),
            modifier = Modifier.fillMaxWidth().height(56.dp)
        ) {
            Icon(Icons.Rounded.Movie, null, tint = Terracotta)
            Spacer(Modifier.width(8.dp))
            Text("Select Recorded Clip → Make Reel", fontSize = 16.sp, fontWeight = FontWeight.Bold, color = Charcoal)
        }
        Spacer(Modifier.height(80.dp))
    }
}

// Screen 3b: Recordings List -> Auto-Edit to Reel
@Composable
fun RecordingsScreen(
    recordings: List<RecordingClip>,
    onMakeReel: (RecordingClip) -> Unit,
    onBack: () -> Unit
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        TextButton(onClick = onBack, contentPadding = PaddingValues(0.dp)) {
            Icon(Icons.Rounded.ArrowBack, null, tint = Charcoal)
            Spacer(Modifier.width(6.dp))
            Text("Back", color = Charcoal, fontWeight = FontWeight.Bold, fontSize = 16.sp)
        }
        Text("My Recordings", fontSize = 24.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
        Text("Tap any recording to auto-edit highlights, add subtitles, and create a 9:16 Reel.", fontSize = 15.sp, color = SlateMuted)

        recordings.forEach { clip ->
            Card(
                colors = CardDefaults.cardColors(containerColor = Color.White),
                shape = RoundedCornerShape(22.dp),
                border = BorderStroke(1.dp, AmberBorder),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Icon(Icons.Rounded.Movie, null, tint = Terracotta)
                        Text(clip.title, fontSize = 18.sp, fontWeight = FontWeight.Bold, color = Charcoal)
                    }
                    Text("${clip.date} • Duration: ${clip.duration}", fontSize = 14.sp, color = SlateMuted)
                    Button(
                        onClick = { onMakeReel(clip) },
                        colors = ButtonDefaults.buttonColors(containerColor = Terracotta),
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier.fillMaxWidth().height(52.dp)
                    ) {
                        Icon(Icons.Rounded.AutoAwesome, null)
                        Spacer(Modifier.width(8.dp))
                        Text("Make Reel (Auto-Edit + Captions)", fontSize = 15.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
        Spacer(Modifier.height(80.dp))
    }
}

// Screen 4: AI Processing & Cooking Analysis
@Composable
fun ProcessingScreen(onDone: () -> Unit) {
    val steps = listOf(
        "Transcribing speech (Hindi / Marathi / English)...",
        "Identifying ingredients & utensils...",
        "Matching spoken steps to video timestamps...",
        "Auto-editing highlights & generating captions..."
    )
    var currentStep by remember { mutableIntStateOf(0) }
    LaunchedEffect(Unit) {
        for (i in steps.indices) {
            delay(750)
            currentStep = i
        }
        delay(600)
        onDone()
    }

    Column(
        modifier = Modifier.fillMaxSize().background(CreamBg).padding(24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center
    ) {
        CircularProgressIndicator(color = Terracotta, strokeWidth = 5.dp, modifier = Modifier.size(56.dp))
        Spacer(Modifier.height(18.dp))
        Text("AI Cooking Analysis", fontSize = 26.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
        Text("Preserving Nani's exact words and visual cues...", fontSize = 15.sp, color = SlateMuted)
        Spacer(Modifier.height(20.dp))
        Card(
            colors = CardDefaults.cardColors(containerColor = Color.White),
            shape = RoundedCornerShape(24.dp),
            border = BorderStroke(1.dp, AmberBorder),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                steps.forEachIndexed { idx, label ->
                    val done = idx <= currentStep
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Icon(Icons.Rounded.CheckCircle, null, tint = if (done) Emerald else Color(0xFFCBD5E1))
                        Text(label, fontSize = 15.sp, fontWeight = FontWeight.Bold, color = if (done) Charcoal else Color(0xFF94A3B8))
                    }
                }
            }
        }
    }
}

// Screen 11: Profile & Settings
@Composable
fun ProfileScreen(kitchenName: String, location: String, cuisine: String, language: String, onBack: () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        TextButton(onClick = onBack, contentPadding = PaddingValues(0.dp)) {
            Icon(Icons.Rounded.ArrowBack, null, tint = Charcoal)
            Spacer(Modifier.width(6.dp))
            Text("Back to Home", color = Charcoal, fontWeight = FontWeight.Bold, fontSize = 16.sp)
        }
        Text("Profile & Settings", fontSize = 24.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
        Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(24.dp), border = BorderStroke(1.dp, AmberBorder), modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(kitchenName, fontSize = 20.sp, fontWeight = FontWeight.Bold, color = Charcoal)
                Text("Location: $location", fontSize = 16.sp, color = SlateMuted)
                Text("Cuisine: $cuisine", fontSize = 16.sp, color = SlateMuted)
                Text("Language: $language", fontSize = 16.sp, color = SlateMuted)
                Text("Smart Pendant: Ready for Pairing", fontSize = 16.sp, color = Emerald, fontWeight = FontWeight.Bold)
            }
        }
    }
}

