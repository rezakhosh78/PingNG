package com.v2ray.ang.ui.compose

import android.app.Activity
import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.Shapes
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat
import com.v2ray.ang.AppConfig
import com.v2ray.ang.R
import com.v2ray.ang.handler.MmkvManager
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

private val LightColor = lightColorScheme(
    primary = Color(0xFF3559A8), // Indigo blue
    onPrimary = Color(0xFFFFFFFF), // White
    primaryContainer = Color(0xFFDCE2FF),
    onPrimaryContainer = Color(0xFF0B1A4B),
    secondary = Color(0xFF006B68), // Teal
    onSecondary = Color(0xFFFFFFFF), // White
    secondaryContainer = Color(0xFF9DF1EC),
    onSecondaryContainer = Color(0xFF00201F),
    tertiary = Color(0xFF6750A4),
    onTertiary = Color(0xFFFFFFFF), // White
    tertiaryContainer = Color(0xFFA0F2D0), // Light Green
    onTertiaryContainer = Color(0xFF00201A), // Dark Teal
    error = Color(0xFFBA1A1A), // Red
    errorContainer = Color(0xFFFFDAD6), // Light Red
    onError = Color(0xFFFFFFFF), // White
    onErrorContainer = Color(0xFF410002), // Dark Red
    background = Color(0xFFF8F9FF),
    onBackground = Color(0xFF1C1B1F), // Near Black
    surface = Color(0xFFF8F9FF),
    onSurface = Color(0xFF1C1B1F), // Near Black
    surfaceVariant = Color(0xFFE2E2EC),
    onSurfaceVariant = Color(0xFF49454F), // Dark Gray
    outline = Color(0xFF79747E), // Medium Gray
    outlineVariant = Color(0xFFCAC4D0), // Light Gray
    inverseSurface = Color(0xFF313033), // Dark Gray
    inverseOnSurface = Color(0xFFF4EFF4), // Very Light Gray
    inversePrimary = Color(0xFFC0C0C0), // Silver Gray
    scrim = Color(0xFF000000), // Black
    surfaceTint = Color(0xFF000000), // Black
    surfaceContainerLowest = Color(0xFFFFFFFF), // White
    surfaceContainerLow = Color(0xFFF3F4FC),
    surfaceContainer = Color(0xFFEFF0F8),
    surfaceContainerHigh = Color(0xFFE9EAF3),
    surfaceContainerHighest = Color(0xFFE3E4ED),
)

private val DarkColor = darkColorScheme(
    primary = Color(0xFFB8C5FF),
    onPrimary = Color(0xFF142B68),
    primaryContainer = Color(0xFF1F377D),
    onPrimaryContainer = Color(0xFFDCE2FF),
    secondary = Color(0xFF80D4D0),
    onSecondary = Color(0xFF003735),
    secondaryContainer = Color(0xFF00504D),
    onSecondaryContainer = Color(0xFF9DF1EC),
    tertiary = Color(0xFFD0BCFF),
    onTertiary = Color(0xFF00382E), // Dark Teal
    tertiaryContainer = Color(0xFF005143), // Teal
    onTertiaryContainer = Color(0xFFA0F2D0), // Light Green
    error = Color(0xFFFFB4AB), // Light Red
    errorContainer = Color(0xFF93000A), // Dark Red
    onError = Color(0xFF690005), // Deep Red
    onErrorContainer = Color(0xFFFFDAD6), // Light Red
    background = Color(0xFF111318),
    onBackground = Color(0xFFE6E1E5), // Light Gray
    surface = Color(0xFF111318),
    onSurface = Color(0xFFE6E1E5), // Light Gray
    surfaceVariant = Color(0xFF45464F),
    onSurfaceVariant = Color(0xFFCAC4D0), // Light Gray
    outline = Color(0xFF938F99), // Grayish Purple
    outlineVariant = Color(0xFF49454F), // Dark Gray
    inverseSurface = Color(0xFFE6E1E5), // Light Gray
    inverseOnSurface = Color(0xFF1C1B1F), // Near Black
    inversePrimary = Color(0xFF000000), // Black
    scrim = Color(0xFF000000), // Black
    surfaceTint = Color(0xFFC0C0C0), // Silver Gray
    surfaceContainerLowest = Color(0xFF0F0F12), // Near Black
    surfaceContainerLow = Color(0xFF191B20),
    surfaceContainer = Color(0xFF1D1F25),
    surfaceContainerHigh = Color(0xFF282A31),
    surfaceContainerHighest = Color(0xFF33353D),
)

// Semantic Colors
val colorPing = Color(0xFF009966) // Green
val colorPingRed = Color(0xFFFF0099) // Pink Red
val colorConfigType = Color(0xFF006B68) // Teal
val colorFabActive = Color(0xFF3559A8) // Indigo blue
val colorFabInactiveLight = Color(0xFF9C9C9C) // Gray
val colorFabInactiveDark = Color(0xFF646464) // Dark Gray
val dividerColorLight = Color(0xFFE0E0E0) // Light Gray
val dividerColorDark = Color(0xFF424242) // Dark Gray

private val AppShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(18.dp),
    large = RoundedCornerShape(24.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

private val PersianFontFamily = FontFamily(
    Font(R.font.vazir_thin, FontWeight.Thin),
    Font(R.font.vazir_light, FontWeight.Light),
    Font(R.font.vazir_regular, FontWeight.Normal),
    Font(R.font.vazir_medium, FontWeight.Medium),
    Font(R.font.vazir_bold, FontWeight.Bold),
    Font(R.font.vazir_black, FontWeight.Black),
)

private fun TextStyle.compactAppText(
    fontFamily: FontFamily,
    heavierDefaultWeight: Boolean,
): TextStyle = copy(
    fontFamily = fontFamily,
    fontSize = fontSize * 0.95f,
    fontWeight = if (heavierDefaultWeight && (fontWeight == null || fontWeight == FontWeight.Normal)) {
        FontWeight.Medium
    } else {
        fontWeight
    },
)

private fun appTypography(fontFamily: FontFamily, heavierDefaultWeight: Boolean): Typography =
    Typography().let { base ->
    Typography(
        displayLarge = base.displayLarge.compactAppText(fontFamily, heavierDefaultWeight),
        displayMedium = base.displayMedium.compactAppText(fontFamily, heavierDefaultWeight),
        displaySmall = base.displaySmall.compactAppText(fontFamily, heavierDefaultWeight),
        headlineLarge = base.headlineLarge.compactAppText(fontFamily, heavierDefaultWeight),
        headlineMedium = base.headlineMedium.compactAppText(fontFamily, heavierDefaultWeight),
        headlineSmall = base.headlineSmall.compactAppText(fontFamily, heavierDefaultWeight),
        titleLarge = base.titleLarge.compactAppText(fontFamily, heavierDefaultWeight),
        titleMedium = base.titleMedium.compactAppText(fontFamily, heavierDefaultWeight)
            .copy(fontSize = 14.sp, fontWeight = FontWeight.SemiBold),
        titleSmall = base.titleSmall.compactAppText(fontFamily, heavierDefaultWeight),
        bodyLarge = base.bodyLarge.compactAppText(fontFamily, heavierDefaultWeight).copy(fontSize = 14.sp),
        bodyMedium = base.bodyMedium.compactAppText(fontFamily, heavierDefaultWeight).copy(fontSize = 12.sp),
        bodySmall = base.bodySmall.compactAppText(fontFamily, heavierDefaultWeight).copy(fontSize = 11.sp),
        labelLarge = base.labelLarge.compactAppText(fontFamily, heavierDefaultWeight).copy(fontSize = 13.sp),
        labelMedium = base.labelMedium.compactAppText(fontFamily, heavierDefaultWeight).copy(fontSize = 11.sp),
        labelSmall = base.labelSmall.compactAppText(fontFamily, heavierDefaultWeight).copy(fontSize = 10.sp),
    )
}

private val PersianAppTypography = appTypography(PersianFontFamily, heavierDefaultWeight = false)
private val EnglishAppTypography = appTypography(FontFamily.SansSerif, heavierDefaultWeight = true)

// Toast Colors 70%
val toastNormalBgLight = Color(0xB3353A3E) // Dark Gray
val toastNormalBgDark = Color(0xB34A4F54) // Darker Gray
val toastSuccessBg = Color(0xB3388E3C) // Green
val toastErrorBg = Color(0xB3D50000) // Red
val toastInfoBg = Color(0xB33F51B5) // Indigo Blue
val toastIconCircleBg = Color(0x33FFFFFF) // Semi-transparent White
val toastTextColor = Color.White // White

object ThemeManager {
    private val _themeMode = MutableStateFlow(
        MmkvManager.decodeSettingsString(AppConfig.PREF_UI_MODE_NIGHT, "0") ?: "0"
    )
    val themeMode: StateFlow<String> = _themeMode.asStateFlow()

    private val _dynamicColorEnabled = MutableStateFlow(
        MmkvManager.decodeSettingsBool(AppConfig.PREF_DYNAMIC_COLOR, true)
    )
    val dynamicColorEnabled: StateFlow<Boolean> = _dynamicColorEnabled.asStateFlow()

    fun setThemeMode(mode: String) {
        MmkvManager.encodeSettings(AppConfig.PREF_UI_MODE_NIGHT, mode)
        _themeMode.value = mode
    }

    fun setDynamicColorEnabled(enabled: Boolean) {
        MmkvManager.encodeSettings(AppConfig.PREF_DYNAMIC_COLOR, enabled)
        _dynamicColorEnabled.value = enabled
    }

    fun refresh() {
        _themeMode.value =
            MmkvManager.decodeSettingsString(AppConfig.PREF_UI_MODE_NIGHT, "0") ?: "0"
        _dynamicColorEnabled.value =
            MmkvManager.decodeSettingsBool(AppConfig.PREF_DYNAMIC_COLOR, true)
    }
}

@Composable
fun resolveDarkTheme(): Boolean {
    val mode by ThemeManager.themeMode.collectAsState()
    return when (mode) {
        "1" -> false
        "2" -> true
        else -> isSystemInDarkTheme()
    }
}

val LocalDarkTheme = compositionLocalOf { false }

@Composable
fun AppTheme(
    darkTheme: Boolean = resolveDarkTheme(),
    content: @Composable () -> Unit
) {
    val dynamicColor by ThemeManager.dynamicColorEnabled.collectAsState()
    val context = LocalContext.current
    val isPersian = context.resources.configuration.locales[0].language == "fa"
    val typography = if (isPersian) PersianAppTypography else EnglishAppTypography
    val colorScheme = when {
        dynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
            if (darkTheme) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        }

        darkTheme -> DarkColor
        else -> LightColor
    }
    val snackbarController = rememberAppSnackbarController()

    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val activity = view.context as? Activity ?: return@SideEffect
            val window = activity.window
            WindowCompat.getInsetsController(window, view).apply {
                isAppearanceLightStatusBars = !darkTheme
                isAppearanceLightNavigationBars = !darkTheme
            }
        }
    }

    CompositionLocalProvider(
        LocalDarkTheme provides darkTheme,
        LocalAppSnackbar provides snackbarController
    ) {
        MaterialTheme(
            colorScheme = colorScheme,
            shapes = AppShapes,
            typography = typography,
        ) {
            Box(modifier = Modifier.fillMaxSize()) {
                AppSnackbarBridge(controller = snackbarController)
                content()
                AppSnackbarHost(hostState = snackbarController.hostState)
            }
        }
    }
}
