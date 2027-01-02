# LiveKit and WebRTC bring their own rules. WebRTC calls these classes from native code.
-keep class livekit.org.webrtc.** { *; }
-keep class livekit.org.jni_zero.** { *; }

# Optional parts of OkHttp that Android does not have.
-dontwarn org.bouncycastle.**
-dontwarn org.conscrypt.**
-dontwarn org.openjsse.**

# Mentioned by the WebRTC library in a function that is never called.
-dontwarn livekit.org.jni_zero.JniZeroJni
