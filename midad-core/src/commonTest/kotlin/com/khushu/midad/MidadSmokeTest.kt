package com.khushu.midad

import kotlin.test.Test
import kotlin.test.assertEquals

class MidadSmokeTest {
    @Test
    fun versionIsDefined() {
        assertEquals(1, MidadEngineInfo.FORMAT_VERSION)
    }
}
