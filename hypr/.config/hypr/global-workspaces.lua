-- Stands in for Omarchy's default.hypr.monitor-workspaces so workspace numbers stay global.
-- Omarchy's tiling bindings call these four functions, keep their names and signatures.
-- default.hypr.monitor-settings calls identities(): its keys must match what
-- omarchy-hyprland-monitor-identity prints, which falls back to the description and
-- then the connector because this module never writes monitors/workspaces state.

local M = { slots = 10 }

function M.identities()
  local identities = {}
  for _, monitor in ipairs(hl.get_monitors()) do
    if not monitor.is_mirror then
      local description = monitor.description or ""
      identities[monitor.name] = description ~= "" and description or monitor.name
    end
  end
  return identities
end

function M.workspace_id(_, slot)
  return slot
end

function M.focus(slot)
  return hl.dsp.focus({ workspace = tostring(slot) })
end

function M.move_window(slot, follow)
  return hl.dsp.window.move({ workspace = tostring(slot), follow = follow ~= false })
end

function M.move_to_monitor(direction)
  return hl.dsp.workspace.move({ monitor = direction })
end

function M.move_window_to_monitor(direction)
  return hl.dsp.window.move({ monitor = direction })
end

o.workspaces = M

return M
