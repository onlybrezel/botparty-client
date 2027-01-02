# LiveKit and WebRTC bring their own rules. WebRTC calls these classes from native code.
-keep class livekit.org.webrtc.** { *; }
-keep class livekit.org.jni_zero.** { *; }

# Optional parts of OkHttp that Android does not have.
-dontwarn org.bouncycastle.**
-dontwarn org.conscrypt.**
-dontwarn org.openjsse.**
