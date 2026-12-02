# Run ONCE as Administrator on Laptop S. Opens the Streamer ports on the Private network
# profile only (set the Wi-Fi / LAN connection to "Private" in Windows settings).
#   TCP 8554 RTSP · TCP 8889 WebRTC page · UDP 8189 WebRTC media · TCP 8000 Streamer API
New-NetFirewallRule -DisplayName "KST Streamer TCP" -Direction Inbound -Protocol TCP `
    -LocalPort 8554, 8889, 8000 -Action Allow -Profile Private
New-NetFirewallRule -DisplayName "KST Streamer UDP" -Direction Inbound -Protocol UDP `
    -LocalPort 8189 -Action Allow -Profile Private
