# JNA finds classes and fields by reflection, and UniFFI's bindings sit on JNA.
-keep class com.sun.jna.** { *; }
-keepclassmembers class * extends com.sun.jna.** { public *; }
-keep class org.plsync.core.** { *; }
-dontwarn java.awt.**
