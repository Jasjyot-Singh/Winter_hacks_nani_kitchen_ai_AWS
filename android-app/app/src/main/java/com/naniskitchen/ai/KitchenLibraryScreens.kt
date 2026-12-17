package com.naniskitchen.ai

import android.net.Uri
import android.widget.MediaController
import android.widget.VideoView
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.launch

private val CardBorder = BorderStroke(1.dp, AmberBorder)
private val Danger = Color(0xFFDC2626)

/** Lower-case, strip "(250g)" style suffixes and punctuation so "Gajar Ka Halwa (250g)" matches "Gajar Ka Halwa". */
fun normDish(s: String): String =
    s.lowercase().replace(Regex("\\(.*?\\)"), " ").replace(Regex("[^a-z0-9 ]"), " ").trim().replace(Regex("\\s+"), " ")

fun sameDish(a: String, b: String): Boolean {
    val x = normDish(a)
    val y = normDish(b)
    if (x.length < 3 || y.length < 3) return false
    return x == y || x.contains(y) || y.contains(x)
}

fun recipeFor(dish: String, recipes: List<RecipeItem>): RecipeItem? = recipes.firstOrNull { sameDish(it.title, dish) }

// ------------------------------------------------------------------------------------------
// KITCHEN: active menu first, then dishes that are not on the menu, with search
// ------------------------------------------------------------------------------------------
@Composable
fun KitchenScreen(
    menuItems: List<MenuEntry>,
    recipes: List<RecipeItem>,
    seasonal: List<SeasonalRec>,
    onRemoveFromMenu: (String) -> Unit,
    onAddToMenu: (String, Int) -> Unit,
    onViewRecipe: (RecipeItem) -> Unit,
    onAddRecipeFor: (String) -> Unit,
    onDeleteRecipe: (RecipeItem) -> Unit = {}
) {
    var search by remember { mutableStateOf("") }
    var priceAsk by remember { mutableStateOf<Pair<String, Int>?>(null) }
    var deleteAsk by remember { mutableStateOf<RecipeItem?>(null) }
    val q = search.trim()

    val activeMenu = menuItems.filter { q.isBlank() || it.name.contains(q, ignoreCase = true) }
    val inactive = recipes.filter { r ->
        menuItems.none { sameDish(it.name, r.title) } && (q.isBlank() || r.title.contains(q, ignoreCase = true))
    }
    val suggestions = seasonal.filter { s ->
        menuItems.none { sameDish(it.name, s.dishName) } && recipes.none { sameDish(it.title, s.dishName) } &&
            (q.isBlank() || s.dishName.contains(q, ignoreCase = true))
    }

    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Text("Kitchen", fontSize = 26.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
        SearchField(search, "Search dishes and recipes...") { search = it }

        SectionHeader("Active menu", menuItems.size, Emerald)
        if (activeMenu.isEmpty()) {
            EmptyNote(
                if (q.isBlank()) "Nothing on the menu yet. Add a dish from below, or tap + to create a new one."
                else "No active dish matches \"$q\"."
            )
        }
        activeMenu.forEach { item ->
            val rec = recipeFor(item.name, recipes)
            DishCard(
                name = item.name,
                subtitle = rec?.let { "${it.cuisine} • ${it.cookTimeMinutes} min" } ?: "No recipe saved yet",
                price = item.priceInr,
                statusColor = Emerald,
                primaryLabel = "Remove",
                primaryIcon = Icons.Rounded.RemoveCircleOutline,
                primaryColor = Danger,
                onPrimary = { onRemoveFromMenu(item.name) },
                secondaryLabel = if (rec != null) "View recipe" else "Add recipe",
                onSecondary = { if (rec != null) onViewRecipe(rec) else onAddRecipeFor(item.name) },
                onDelete = rec?.let { { deleteAsk = it } }
            )
        }

        Spacer(Modifier.height(4.dp))
        SectionHeader("Not on the menu", inactive.size, SlateMuted)
        if (inactive.isEmpty()) {
            EmptyNote(if (q.isBlank()) "All your saved recipes are on the menu." else "No inactive dish matches \"$q\".")
        }
        inactive.forEach { r ->
            DishCard(
                name = r.title,
                subtitle = "${r.cuisine} • ${r.cookTimeMinutes} min • serves ${r.servings}",
                price = null,
                statusColor = Color(0xFF94A3B8),
                primaryLabel = "Add to menu",
                primaryIcon = Icons.Rounded.AddCircleOutline,
                primaryColor = Terracotta,
                onPrimary = { priceAsk = r.title to 180 },
                secondaryLabel = "View recipe",
                onSecondary = { onViewRecipe(r) },
                onDelete = { deleteAsk = r }
            )
        }

        if (suggestions.isNotEmpty()) {
            Spacer(Modifier.height(4.dp))
            SectionHeader("Suggested for this season", suggestions.size, Saffron)
            suggestions.forEach { s ->
                DishCard(
                    name = s.dishName,
                    subtitle = "${s.festival} • ${s.reason}",
                    price = s.priceInr,
                    statusColor = Saffron,
                    primaryLabel = "Add to menu",
                    primaryIcon = Icons.Rounded.AddCircleOutline,
                    primaryColor = Terracotta,
                    onPrimary = { priceAsk = s.dishName to s.priceInr },
                    secondaryLabel = "Add recipe",
                    onSecondary = { onAddRecipeFor(s.dishName) }
                )
            }
        }
        Spacer(Modifier.height(150.dp))
    }

    deleteAsk?.let { r ->
        AlertDialog(
            onDismissRequest = { deleteAsk = null },
            title = { Text("Delete recipe?", fontWeight = FontWeight.Bold) },
            text = { Text("\"${r.title}\" will be removed from your saved recipes. If it is on the menu, it stays there until you remove it.") },
            confirmButton = {
                TextButton(onClick = { deleteAsk = null; onDeleteRecipe(r) }) { Text("Delete", color = Danger, fontWeight = FontWeight.Bold) }
            },
            dismissButton = { TextButton(onClick = { deleteAsk = null }) { Text("Keep", color = SlateMuted) } }
        )
    }

    priceAsk?.let { (dish, suggested) ->
        var price by remember(dish) { mutableStateOf(suggested.toString()) }
        AlertDialog(
            onDismissRequest = { priceAsk = null },
            title = { Text("Add to menu", fontWeight = FontWeight.Bold) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(dish, fontWeight = FontWeight.SemiBold, color = Charcoal)
                    OutlinedTextField(
                        value = price,
                        onValueChange = { price = it.filter(Char::isDigit).take(5) },
                        label = { Text("Selling price (₹)") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        shape = RoundedCornerShape(14.dp)
                    )
                }
            },
            confirmButton = {
                TextButton(onClick = { onAddToMenu(dish, price.toIntOrNull() ?: suggested); priceAsk = null }) {
                    Text("Add", fontWeight = FontWeight.Bold, color = Terracotta)
                }
            },
            dismissButton = { TextButton(onClick = { priceAsk = null }) { Text("Cancel", color = SlateMuted) } }
        )
    }
}

@Composable
private fun SearchField(value: String, hint: String, onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value,
        onValueChange = onChange,
        singleLine = true,
        leadingIcon = { Icon(Icons.Rounded.Search, null, tint = SlateMuted) },
        trailingIcon = {
            if (value.isNotEmpty()) IconButton(onClick = { onChange("") }) { Icon(Icons.Rounded.Close, null, tint = SlateMuted) }
        },
        placeholder = { Text(hint, color = SlateMuted) },
        shape = RoundedCornerShape(18.dp),
        colors = OutlinedTextFieldDefaults.colors(
            focusedContainerColor = Color.White, unfocusedContainerColor = Color.White,
            focusedBorderColor = Terracotta, unfocusedBorderColor = AmberBorder
        ),
        modifier = Modifier.fillMaxWidth()
    )
}

@Composable
private fun SectionHeader(title: String, count: Int, dot: Color) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Box(Modifier.size(10.dp).clip(CircleShape).background(dot))
        Text(title, fontSize = 18.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
        Text(
            "$count", fontSize = 14.sp, fontWeight = FontWeight.Bold, color = SlateMuted,
            modifier = Modifier.clip(RoundedCornerShape(10.dp)).background(AmberLight).padding(horizontal = 8.dp, vertical = 2.dp)
        )
    }
}

@Composable
private fun EmptyNote(text: String) {
    Text(
        text, fontSize = 14.sp, color = SlateMuted,
        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Color.White).padding(16.dp)
    )
}

@Composable
private fun DishCard(
    name: String, subtitle: String, price: Int?, statusColor: Color,
    primaryLabel: String, primaryIcon: ImageVector, primaryColor: Color, onPrimary: () -> Unit,
    secondaryLabel: String, onSecondary: () -> Unit,
    onDelete: (() -> Unit)? = null
) {
    Card(
        colors = CardDefaults.cardColors(containerColor = Color.White),
        shape = RoundedCornerShape(22.dp), border = CardBorder, modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text(name, fontSize = 18.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
                    Text(subtitle, fontSize = 13.sp, color = SlateMuted, maxLines = 2)
                }
                if (price != null) Text("₹$price", fontSize = 18.sp, fontWeight = FontWeight.ExtraBold, color = statusColor)
                if (onDelete != null) {
                    IconButton(onClick = onDelete, modifier = Modifier.size(32.dp)) {
                        Icon(Icons.Rounded.DeleteOutline, "Delete recipe", tint = Danger, modifier = Modifier.size(22.dp))
                    }
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                OutlinedButton(
                    onClick = onPrimary, shape = RoundedCornerShape(14.dp), border = BorderStroke(1.5.dp, primaryColor),
                    contentPadding = PaddingValues(horizontal = 10.dp), modifier = Modifier.weight(1f).height(44.dp)
                ) {
                    Icon(primaryIcon, null, tint = primaryColor, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(primaryLabel, color = primaryColor, fontWeight = FontWeight.Bold, fontSize = 13.sp, maxLines = 1)
                }
                Button(
                    onClick = onSecondary, shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = Charcoal),
                    contentPadding = PaddingValues(horizontal = 10.dp), modifier = Modifier.weight(1f).height(44.dp)
                ) {
                    Icon(Icons.Rounded.MenuBook, null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(secondaryLabel, fontWeight = FontWeight.Bold, fontSize = 13.sp, maxLines = 1)
                }
            }
        }
    }
}

// ------------------------------------------------------------------------------------------
// RECIPE PAGE (opened from the kitchen)
// ------------------------------------------------------------------------------------------
@Composable
fun RecipeScreen(
    recipe: RecipeItem,
    onMenu: Boolean,
    onBack: () -> Unit,
    onToggleMenu: () -> Unit,
    onDelete: () -> Unit
) {
    var confirmDelete by remember { mutableStateOf(false) }
    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        TextButton(onClick = onBack, contentPadding = PaddingValues(0.dp)) {
            Icon(Icons.Rounded.ArrowBack, null, tint = Charcoal)
            Spacer(Modifier.width(6.dp))
            Text("Back to Kitchen", color = Charcoal, fontWeight = FontWeight.Bold, fontSize = 16.sp)
        }
        Text(recipe.title, fontSize = 26.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
        if (recipe.description.isNotBlank()) Text(recipe.description, fontSize = 15.sp, color = SlateMuted)

        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
            InfoChip(Icons.Rounded.Timer, "Prep ${recipe.prepTimeMinutes}m", Modifier.weight(1f))
            InfoChip(Icons.Rounded.LocalFireDepartment, "Cook ${recipe.cookTimeMinutes}m", Modifier.weight(1f))
            InfoChip(Icons.Rounded.Group, "Serves ${recipe.servings}", Modifier.weight(1f))
        }

        Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(24.dp), border = CardBorder) {
            Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Ingredients", fontSize = 18.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
                if (recipe.ingredients.isEmpty()) Text("No ingredients saved.", color = SlateMuted, fontSize = 14.sp)
                recipe.ingredients.forEach { ing ->
                    val qty = if (ing.estimatedQuantity > 0) "${fmt(ing.estimatedQuantity)} ${ing.unit}".trim() else ""
                    Row(
                        Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Color(0xFFFFFBEB))
                            .padding(horizontal = 12.dp, vertical = 10.dp),
                        horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(ing.name, fontWeight = FontWeight.SemiBold, color = Charcoal, modifier = Modifier.weight(1f))
                        if (qty.isNotBlank()) Text(qty, fontWeight = FontWeight.ExtraBold, color = Saffron)
                    }
                }
            }
        }

        Card(colors = CardDefaults.cardColors(containerColor = Color.White), shape = RoundedCornerShape(24.dp), border = CardBorder) {
            Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text("Method", fontSize = 18.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
                if (recipe.timeline.isEmpty()) Text("No steps saved.", color = SlateMuted, fontSize = 14.sp)
                recipe.timeline.forEach { step ->
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.Top) {
                        Box(Modifier.size(30.dp).clip(CircleShape).background(Terracotta), contentAlignment = Alignment.Center) {
                            Text("${step.stepNumber}", color = Color.White, fontWeight = FontWeight.ExtraBold, fontSize = 14.sp)
                        }
                        Column(verticalArrangement = Arrangement.spacedBy(2.dp), modifier = Modifier.weight(1f)) {
                            Text(step.translatedInstruction, fontSize = 15.sp, color = Charcoal, fontWeight = FontWeight.Medium)
                            if (step.visualCue.isNotBlank()) {
                                Text("Look for: ${step.visualCue}", fontSize = 13.sp, fontStyle = FontStyle.Italic, color = SlateMuted)
                            }
                        }
                    }
                }
            }
        }

        if (recipe.tips.isNotEmpty()) {
            Card(
                colors = CardDefaults.cardColors(containerColor = AmberLight),
                shape = RoundedCornerShape(24.dp), border = BorderStroke(1.dp, Color(0xFFFCD34D))
            ) {
                Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Nani's tips", fontSize = 18.sp, fontWeight = FontWeight.ExtraBold, color = Color(0xFF92400E))
                    recipe.tips.forEach { Text("•  $it", fontSize = 14.sp, color = Color(0xFF78350F)) }
                }
            }
        }

        Button(
            onClick = onToggleMenu, shape = RoundedCornerShape(20.dp),
            colors = ButtonDefaults.buttonColors(containerColor = if (onMenu) Danger else Terracotta),
            modifier = Modifier.fillMaxWidth().height(54.dp)
        ) {
            Icon(if (onMenu) Icons.Rounded.RemoveCircleOutline else Icons.Rounded.AddCircleOutline, null)
            Spacer(Modifier.width(8.dp))
            Text(if (onMenu) "Remove from active menu" else "Add to menu", fontSize = 16.sp, fontWeight = FontWeight.Bold)
        }
        TextButton(onClick = { confirmDelete = true }, modifier = Modifier.align(Alignment.CenterHorizontally)) {
            Text("Delete this recipe", color = Danger, fontWeight = FontWeight.SemiBold)
        }
        Spacer(Modifier.height(90.dp))
    }

    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("Delete recipe?", fontWeight = FontWeight.Bold) },
            text = { Text("\"${recipe.title}\" will be removed from your saved recipes. If it is on the menu, it stays there until you remove it.") },
            confirmButton = {
                TextButton(onClick = { confirmDelete = false; onDelete() }) { Text("Delete", color = Danger, fontWeight = FontWeight.Bold) }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Keep", color = SlateMuted) } }
        )
    }
}

private fun fmt(d: Double): String =
    if (d == d.toLong().toDouble()) d.toLong().toString() else "%.2f".format(d).trimEnd('0').trimEnd('.')

@Composable
private fun InfoChip(icon: ImageVector, text: String, modifier: Modifier) {
    Row(
        modifier.clip(RoundedCornerShape(14.dp)).background(Color.White).padding(vertical = 10.dp),
        horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(icon, null, tint = Terracotta, modifier = Modifier.size(16.dp))
        Spacer(Modifier.width(4.dp))
        Text(text, fontSize = 13.sp, fontWeight = FontWeight.Bold, color = Charcoal, maxLines = 1)
    }
}

// ------------------------------------------------------------------------------------------
// ADD A NEW DISH (type it, or speak the whole recipe and let the AI organise it)
// ------------------------------------------------------------------------------------------
@Composable
fun AddDishDialog(
    initialName: String,
    onDismiss: () -> Unit,
    onDictate: (String, (String) -> Unit) -> Unit,
    onStructure: suspend (String) -> org.json.JSONObject?,
    onSave: suspend (NewDish) -> Boolean
) {
    val scope = rememberCoroutineScope()
    var name by remember { mutableStateOf(initialName) }
    var price by remember { mutableStateOf("180") }
    var addToMenu by remember { mutableStateOf(true) }
    var ingredients by remember { mutableStateOf("") }
    var steps by remember { mutableStateOf("") }
    var servings by remember { mutableStateOf("4") }
    var cookMin by remember { mutableStateOf("30") }
    var description by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var note by remember { mutableStateOf<String?>(null) }

    fun fillFrom(j: org.json.JSONObject) {
        if (name.isBlank()) name = j.optString("title", name)
        description = j.optString("description", description)
        j.optInt("servings", 0).takeIf { it > 0 }?.let { servings = it.toString() }
        j.optInt("cookTimeMinutes", 0).takeIf { it > 0 }?.let { cookMin = it.toString() }
        j.optJSONArray("ingredients")?.let { a ->
            ingredients = (0 until a.length()).joinToString("\n") { i ->
                val o = a.optJSONObject(i)
                val q = o?.optDouble("estimatedQuantity", 0.0) ?: 0.0
                val qty = if (q > 0) "${fmt(q)} ${o?.optString("unit").orEmpty()} " else ""
                "$qty${o?.optString("name").orEmpty()}".trim()
            }
        }
        j.optJSONArray("steps")?.let { a ->
            steps = (0 until a.length()).joinToString("\n") { i -> a.optJSONObject(i)?.optString("instruction").orEmpty() }
        }
    }

    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        Surface(color = CreamBg, modifier = Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().imePadding()) {
                Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = onDismiss) { Icon(Icons.Rounded.Close, null, tint = Charcoal) }
                    Text("Add a new dish", fontSize = 20.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
                }
                Column(
                    Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 18.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp)
                ) {
                    Button(
                        onClick = {
                            onDictate("Speak your whole recipe: name, ingredients and steps") { spoken ->
                                scope.launch {
                                    busy = true
                                    note = "Organising your recipe..."
                                    val j = onStructure(spoken)
                                    if (j != null) {
                                        fillFrom(j)
                                        note = "Done. Please check the details below and save."
                                    } else {
                                        ingredients = ingredients.ifBlank { spoken }
                                        note = "Could not organise it automatically. Your words are in the ingredients box."
                                    }
                                    busy = false
                                }
                            }
                        },
                        enabled = !busy, shape = RoundedCornerShape(18.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = Terracotta),
                        modifier = Modifier.fillMaxWidth().height(58.dp)
                    ) {
                        Icon(Icons.Rounded.Mic, null)
                        Spacer(Modifier.width(8.dp))
                        Text("Speak the whole recipe", fontSize = 16.sp, fontWeight = FontWeight.Bold)
                    }
                    if (busy) LinearProgressIndicator(Modifier.fillMaxWidth(), color = Terracotta)
                    note?.let { Text(it, fontSize = 13.sp, color = SlateMuted) }

                    FormField("Dish name", name, { name = it })
                    FormField("Price (₹)", price, { price = it.filter(Char::isDigit).take(5) }, number = true)
                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                        Text("Add to active menu now", Modifier.weight(1f), fontWeight = FontWeight.SemiBold, color = Charcoal)
                        Switch(checked = addToMenu, onCheckedChange = { addToMenu = it }, colors = SwitchDefaults.colors(checkedTrackColor = Emerald))
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        FormField("Serves", servings, { servings = it.filter(Char::isDigit).take(3) }, number = true, modifier = Modifier.weight(1f))
                        FormField("Cook time (min)", cookMin, { cookMin = it.filter(Char::isDigit).take(3) }, number = true, modifier = Modifier.weight(1f))
                    }
                    FormField(
                        "Ingredients (one per line)", ingredients, { ingredients = it }, lines = 5,
                        onMic = { onDictate("Say the ingredients") { t -> ingredients = (ingredients.trimEnd() + "\n" + t).trim() } }
                    )
                    FormField(
                        "Method (one step per line)", steps, { steps = it }, lines = 6,
                        onMic = { onDictate("Say the steps") { t -> steps = (steps.trimEnd() + "\n" + t).trim() } }
                    )
                    Spacer(Modifier.height(8.dp))
                }
                Button(
                    onClick = {
                        scope.launch {
                            busy = true
                            val ok = onSave(
                                NewDish(
                                    title = name, priceInr = price.toIntOrNull() ?: 180, addToMenu = addToMenu,
                                    ingredients = ingredients.lines(), steps = steps.lines(), servings = servings.toIntOrNull() ?: 4,
                                    cookMinutes = cookMin.toIntOrNull() ?: 30, description = description
                                )
                            )
                            busy = false
                            if (ok) onDismiss() else note = "Could not save right now. Check the connection and try again."
                        }
                    },
                    enabled = name.isNotBlank() && !busy, shape = RoundedCornerShape(20.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = Emerald),
                    modifier = Modifier.fillMaxWidth().padding(18.dp).height(56.dp)
                ) {
                    Icon(Icons.Rounded.Check, null)
                    Spacer(Modifier.width(8.dp))
                    Text("Save dish", fontSize = 17.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
private fun FormField(
    label: String, value: String, onChange: (String) -> Unit, modifier: Modifier = Modifier.fillMaxWidth(),
    number: Boolean = false, lines: Int = 1, onMic: (() -> Unit)? = null
) {
    OutlinedTextField(
        value = value, onValueChange = onChange, label = { Text(label) },
        singleLine = lines == 1, minLines = lines, maxLines = if (lines == 1) 1 else lines + 6,
        keyboardOptions = KeyboardOptions(keyboardType = if (number) KeyboardType.Number else KeyboardType.Text),
        trailingIcon = onMic?.let { mic -> { IconButton(onClick = mic) { Icon(Icons.Rounded.Mic, "Speak", tint = Terracotta) } } },
        shape = RoundedCornerShape(16.dp),
        colors = OutlinedTextFieldDefaults.colors(
            focusedContainerColor = Color.White, unfocusedContainerColor = Color.White,
            focusedBorderColor = Terracotta, unfocusedBorderColor = AmberBorder, focusedLabelColor = Terracotta
        ),
        modifier = modifier
    )
}

// ------------------------------------------------------------------------------------------
// VIDEO LIBRARY: only AI-edited videos
// ------------------------------------------------------------------------------------------
@Composable
fun LibraryScreen(
    videos: List<EditedVideo>,
    onPlay: (EditedVideo) -> Unit,
    onDelete: (EditedVideo) -> Unit,
    onCreate: () -> Unit
) {
    var search by remember { mutableStateOf("") }
    var toDelete by remember { mutableStateOf<EditedVideo?>(null) }
    val context = androidx.compose.ui.platform.LocalContext.current
    val shown = videos.filter { search.isBlank() || it.title.contains(search, ignoreCase = true) }

    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Text("Video Library", fontSize = 26.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
        Text("Your AI-edited reels, ready to share.", fontSize = 14.sp, color = SlateMuted)
        if (videos.size > 3) SearchField(search, "Search videos...") { search = it }

        if (videos.isEmpty()) {
            Card(
                colors = CardDefaults.cardColors(containerColor = Color.White),
                shape = RoundedCornerShape(24.dp), border = CardBorder, modifier = Modifier.fillMaxWidth()
            ) {
                Column(
                    Modifier.padding(24.dp).fillMaxWidth(),
                    horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Icon(Icons.Rounded.VideoLibrary, null, tint = Terracotta, modifier = Modifier.size(44.dp))
                    Text("No edited videos yet", fontSize = 18.sp, fontWeight = FontWeight.Bold, color = Charcoal)
                    Text("Record or upload a cooking video and let the AI edit it into a reel.", fontSize = 14.sp, color = SlateMuted)
                    Button(onClick = onCreate, shape = RoundedCornerShape(16.dp), colors = ButtonDefaults.buttonColors(containerColor = Terracotta)) {
                        Text("Create a video", fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
        shown.forEach { v ->
            Card(
                onClick = { onPlay(v) },
                colors = CardDefaults.cardColors(containerColor = Color.White),
                shape = RoundedCornerShape(22.dp), border = CardBorder, modifier = Modifier.fillMaxWidth()
            ) {
                Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    Box(Modifier.size(56.dp).clip(RoundedCornerShape(16.dp)).background(Charcoal), contentAlignment = Alignment.Center) {
                        Icon(Icons.Rounded.PlayArrow, null, tint = Color.White, modifier = Modifier.size(30.dp))
                    }
                    Column(Modifier.weight(1f)) {
                        Text(v.title.ifBlank { "Nani's Kitchen Reel" }, fontSize = 16.sp, fontWeight = FontWeight.Bold, color = Charcoal, maxLines = 1)
                        Text(formatWhen(v.createdAt), fontSize = 13.sp, color = SlateMuted)
                    }
                    IconButton(onClick = { downloadToGallery(context, v) }) { Icon(Icons.Rounded.Download, "Download", tint = Terracotta) }
                    IconButton(onClick = { toDelete = v }) { Icon(Icons.Rounded.Delete, "Delete", tint = Danger) }
                }
            }
        }
        Spacer(Modifier.height(90.dp))
    }

    toDelete?.let { v ->
        AlertDialog(
            onDismissRequest = { toDelete = null },
            title = { Text("Remove from library?", fontWeight = FontWeight.Bold) },
            text = { Text("The video will no longer be listed here.") },
            confirmButton = {
                TextButton(onClick = { toDelete = null; onDelete(v) }) { Text("Remove", color = Danger, fontWeight = FontWeight.Bold) }
            },
            dismissButton = { TextButton(onClick = { toDelete = null }) { Text("Keep", color = SlateMuted) } }
        )
    }
}

/** Saves an edited video to the phone's Movies folder (shows up in the gallery) with the system download manager. */
fun downloadToGallery(context: android.content.Context, v: EditedVideo) {
    val name = (v.title.ifBlank { "Nani's Kitchen Reel" }.replace(Regex("[^A-Za-z0-9 _-]"), "").trim().ifBlank { "Nani Reel" }) +
        " " + v.videoId.takeLast(6) + ".mp4"
    runCatching {
        val req = android.app.DownloadManager.Request(Uri.parse(v.videoUrl))
            .setTitle(name)
            .setDescription("Nani's Kitchen video")
            .setMimeType("video/mp4")
            .setNotificationVisibility(android.app.DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalPublicDir(android.os.Environment.DIRECTORY_MOVIES, "Nani's Kitchen/$name")
        (context.getSystemService(android.content.Context.DOWNLOAD_SERVICE) as android.app.DownloadManager).enqueue(req)
    }.onSuccess {
        android.widget.Toast.makeText(context, "Downloading to your gallery (Movies)...", android.widget.Toast.LENGTH_SHORT).show()
    }.onFailure {
        android.widget.Toast.makeText(context, "Could not start the download", android.widget.Toast.LENGTH_SHORT).show()
    }
}

fun formatWhen(iso: String): String = runCatching {
    java.time.Instant.parse(iso).atZone(java.time.ZoneId.systemDefault())
        .format(java.time.format.DateTimeFormatter.ofPattern("d MMM yyyy, h:mm a"))
}.getOrDefault("")

@Composable
fun VideoPlayerScreen(video: EditedVideo, onBack: () -> Unit) {
    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        TextButton(onClick = onBack, contentPadding = PaddingValues(0.dp)) {
            Icon(Icons.Rounded.ArrowBack, null, tint = Charcoal)
            Spacer(Modifier.width(6.dp))
            Text("Back to Library", color = Charcoal, fontWeight = FontWeight.Bold, fontSize = 16.sp)
        }
        Text(video.title.ifBlank { "Nani's Kitchen Reel" }, fontSize = 22.sp, fontWeight = FontWeight.ExtraBold, color = Charcoal)
        Text(formatWhen(video.createdAt), fontSize = 13.sp, color = SlateMuted)
        Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
            Box(Modifier.width(240.dp).aspectRatio(9f / 16f).clip(RoundedCornerShape(24.dp)).background(Color.Black)) {
                AndroidView(
                    factory = { ctx ->
                        VideoView(ctx).apply {
                            setVideoURI(Uri.parse(video.videoUrl))
                            val mc = MediaController(ctx)
                            mc.setAnchorView(this)
                            setMediaController(mc)
                            setOnPreparedListener { mp -> mp.isLooping = true; start() }
                        }
                    },
                    modifier = Modifier.fillMaxSize()
                )
            }
        }
        Spacer(Modifier.height(90.dp))
    }
}
