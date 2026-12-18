-- Add these lines to ~/.config/hypr/bindings.lua after backing it up.
-- Fn+F7 uses the model-specific scan-code mapping installed by setup.sh.
local msi_cooling = (os.getenv("HOME") or "") .. "/.local/bin/msi-cooling"
o.rebind("XF86Launch3", "Cycle cooling modes (Fn+F7)", msi_cooling .. " cycle")
o.rebind("SUPER + F7", "Cycle cooling modes", msi_cooling .. " cycle")
o.rebind("SUPER + SHIFT + F7", "Cycle cooling modes", msi_cooling .. " cycle")
o.rebind("SUPER + CTRL + F7", "Dynamic cooling", msi_cooling .. " dynamic")
o.rebind("SUPER + ALT + F7", "Cooling mode and temperature", msi_cooling .. " status")
