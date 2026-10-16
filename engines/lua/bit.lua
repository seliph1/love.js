--[[
Pure Lua implementation of the LuaJIT/Lua BitOp "bit" module API
(http://bitop.luajit.org/api.html) for love.js builds that run on PUC Lua 5.1
without a native bit library (e.g. the LÖVE 11.5 web engine).

All operations work on 32-bit integers and return signed 32-bit results,
matching LuaJIT semantics. The LÖVE 12 web engine ships the native C
version of Lua BitOp, so this file is only used as a fallback.

MIT License
]]

local floor = math.floor
local tonumber = tonumber
local select = select
local error = error
local concat = table.concat

local MOD = 4294967296 -- 2^32
local SIGN = 2147483648 -- 2^31

-- converts any number to an unsigned 32-bit integer (0 .. 2^32-1)
local function u32(x)
  local n = tonumber(x)
  if n == nil then
    error("bad argument (number expected, got " .. type(x) .. ")", 3)
  end
  -- LuaJIT rounds non-integral values to the nearest integer
  n = floor(n + 0.5)
  return n % MOD
end

-- converts an unsigned 32-bit integer to a signed one
local function s32(x)
  if x >= SIGN then
    return x - MOD
  end
  return x
end

-- precomputed 4-bit lookup tables
local AND, OR, XOR = {}, {}, {}
for a = 0, 15 do
  for b = 0, 15 do
    local ra, ro, rx, m = 0, 0, 0, 1
    local x, y = a, b
    for _ = 1, 4 do
      local bx, by = x % 2, y % 2
      if bx == 1 and by == 1 then ra = ra + m end
      if bx == 1 or by == 1 then ro = ro + m end
      if bx ~= by then rx = rx + m end
      x, y, m = (x - bx)/2, (y - by)/2, m*2
    end
    local k = a*16 + b
    AND[k], OR[k], XOR[k] = ra, ro, rx
  end
end

local function op2(t, a, b)
  local r, m = 0, 1
  for _ = 1, 8 do
    local na, nb = a % 16, b % 16
    r = r + t[na*16 + nb]*m
    a, b, m = (a - na)/16, (b - nb)/16, m*16
  end
  return r
end

local function fold(t, x, ...)
  local r = u32(x)
  for i = 1, select('#', ...) do
    r = op2(t, r, u32((select(i, ...))))
  end
  return s32(r)
end

local bit = {}

function bit.tobit(x)
  return s32(u32(x))
end

function bit.bnot(x)
  return s32(MOD - 1 - u32(x))
end

function bit.band(...)
  return fold(AND, ...)
end

function bit.bor(...)
  return fold(OR, ...)
end

function bit.bxor(...)
  return fold(XOR, ...)
end

function bit.lshift(x, n)
  n = u32(n) % 32
  return s32((u32(x)*2^n) % MOD)
end

function bit.rshift(x, n)
  n = u32(n) % 32
  return s32(floor(u32(x)/2^n))
end

function bit.arshift(x, n)
  n = u32(n) % 32
  return s32(floor(s32(u32(x))/2^n) % MOD)
end

function bit.rol(x, n)
  n = u32(n) % 32
  local u = u32(x)
  return s32((u*2^n) % MOD + floor(u/2^(32 - n)))
end

function bit.ror(x, n)
  n = u32(n) % 32
  local u = u32(x)
  return s32(floor(u/2^n) + (u*2^(32 - n)) % MOD)
end

function bit.bswap(x)
  local u = u32(x)
  local b0 = u % 256; u = (u - b0)/256
  local b1 = u % 256; u = (u - b1)/256
  local b2 = u % 256; u = (u - b2)/256
  local b3 = u % 256
  return s32(((b0*256 + b1)*256 + b2)*256 + b3)
end

local hexlower = "0123456789abcdef"
local hexupper = "0123456789ABCDEF"
function bit.tohex(x, n)
  n = n == nil and 8 or bit.tobit(n)
  local digits = hexlower
  if n < 0 then
    n = -n
    digits = hexupper
  end
  if n > 8 then n = 8 end
  local u = u32(x)
  local out = {}
  for i = n, 1, -1 do
    local d = u % 16
    out[i] = digits:sub(d + 1, d + 1)
    u = (u - d)/16
  end
  return concat(out)
end

return bit
