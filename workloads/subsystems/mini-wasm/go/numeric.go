package miniwasm

import (
	"math"
	"math/bits"
)

func truth(b bool) uint64 {
	if b {
		return 1
	}
	return 0
}
func as32(x uint64) float32 { return math.Float32frombits(uint32(x)) }
func as64(x uint64) float64 { return math.Float64frombits(x) }
func floatBits32(x float32) uint64 {
	if x != x {
		return 0x7fc00000
	}
	return uint64(math.Float32bits(x))
}
func floatBits64(x float64) uint64 {
	if x != x {
		return 0x7ff8000000000000
	}
	return math.Float64bits(x)
}
func trunc(x float64, signed, wide bool) uint64 {
	x = math.Trunc(x)
	bound := float64(1 << 31)
	if wide {
		bound = 1 << 63
	}
	var v uint64
	if signed {
		if !(x >= -bound && x < bound) {
			panic(trap)
		}
		v = uint64(int64(x))
	} else {
		if !(x >= 0 && x < 2*bound) {
			panic(trap)
		}
		v = uint64(x)
	}
	if wide {
		return v
	}
	return uint64(uint32(v))
}

func numeric(op byte, a, b uint64) uint64 {
	switch op {
	case 0x45, 0x50:
		return truth(a == 0)
	case 0x46, 0x51:
		return truth(a == b)
	case 0x47, 0x52:
		return truth(a != b)
	case 0x48:
		return truth(int32(a) < int32(b))
	case 0x49, 0x54:
		return truth(a < b)
	case 0x4a:
		return truth(int32(a) > int32(b))
	case 0x4b, 0x56:
		return truth(a > b)
	case 0x4c:
		return truth(int32(a) <= int32(b))
	case 0x4d, 0x58:
		return truth(a <= b)
	case 0x4e:
		return truth(int32(a) >= int32(b))
	case 0x4f, 0x5a:
		return truth(a >= b)
	case 0x53:
		return truth(int64(a) < int64(b))
	case 0x55:
		return truth(int64(a) > int64(b))
	case 0x57:
		return truth(int64(a) <= int64(b))
	case 0x59:
		return truth(int64(a) >= int64(b))
	case 0x5b:
		return truth(as32(a) == as32(b))
	case 0x5c:
		return truth(as32(a) != as32(b))
	case 0x5d:
		return truth(as32(a) < as32(b))
	case 0x5e:
		return truth(as32(a) > as32(b))
	case 0x5f:
		return truth(as32(a) <= as32(b))
	case 0x60:
		return truth(as32(a) >= as32(b))
	case 0x61:
		return truth(as64(a) == as64(b))
	case 0x62:
		return truth(as64(a) != as64(b))
	case 0x63:
		return truth(as64(a) < as64(b))
	case 0x64:
		return truth(as64(a) > as64(b))
	case 0x65:
		return truth(as64(a) <= as64(b))
	case 0x66:
		return truth(as64(a) >= as64(b))
	case 0x67:
		return uint64(bits.LeadingZeros32(uint32(a)))
	case 0x68:
		return uint64(bits.TrailingZeros32(uint32(a)))
	case 0x69:
		return uint64(bits.OnesCount32(uint32(a)))
	case 0x6a:
		return uint64(uint32(a + b))
	case 0x6b:
		return uint64(uint32(a - b))
	case 0x6c:
		return uint64(uint32(a * b))
	case 0x6d:
		if b == 0 || a == 1<<31 && b == 0xffffffff {
			panic(trap)
		}
		return uint64(uint32(int32(a) / int32(b)))
	case 0x6e, 0x80:
		if b == 0 {
			panic(trap)
		}
		return a / b
	case 0x6f:
		if b == 0 {
			panic(trap)
		}
		return uint64(uint32(int32(a) % int32(b)))
	case 0x70, 0x82:
		if b == 0 {
			panic(trap)
		}
		return a % b
	case 0x71, 0x83:
		return a & b
	case 0x72, 0x84:
		return a | b
	case 0x73, 0x85:
		return a ^ b
	case 0x74:
		return uint64(uint32(a) << (b & 31))
	case 0x75:
		return uint64(uint32(int32(a) >> (b & 31)))
	case 0x76:
		return a >> (b & 31)
	case 0x77:
		return uint64(bits.RotateLeft32(uint32(a), int(b&31)))
	case 0x78:
		return uint64(bits.RotateLeft32(uint32(a), -int(b&31)))
	case 0x79:
		return uint64(bits.LeadingZeros64(a))
	case 0x7a:
		return uint64(bits.TrailingZeros64(a))
	case 0x7b:
		return uint64(bits.OnesCount64(a))
	case 0x7c:
		return a + b
	case 0x7d:
		return a - b
	case 0x7e:
		return a * b
	case 0x7f:
		if b == 0 || a == 1<<63 && b == math.MaxUint64 {
			panic(trap)
		}
		return uint64(int64(a) / int64(b))
	case 0x81:
		if b == 0 {
			panic(trap)
		}
		return uint64(int64(a) % int64(b))
	case 0x86:
		return a << (b & 63)
	case 0x87:
		return uint64(int64(a) >> (b & 63))
	case 0x88:
		return a >> (b & 63)
	case 0x89:
		return bits.RotateLeft64(a, int(b&63))
	case 0x8a:
		return bits.RotateLeft64(a, -int(b&63))
	case 0x8b:
		return a & 0x7fffffff
	case 0x8c:
		return a ^ 0x80000000
	case 0x8d:
		return floatBits32(float32(math.Ceil(float64(as32(a)))))
	case 0x8e:
		return floatBits32(float32(math.Floor(float64(as32(a)))))
	case 0x8f:
		return floatBits32(float32(math.Trunc(float64(as32(a)))))
	case 0x90:
		return floatBits32(float32(math.RoundToEven(float64(as32(a)))))
	case 0x91:
		return floatBits32(float32(math.Sqrt(float64(as32(a)))))
	case 0x92:
		return floatBits32(as32(a) + as32(b))
	case 0x93:
		return floatBits32(as32(a) - as32(b))
	case 0x94:
		return floatBits32(as32(a) * as32(b))
	case 0x95:
		return floatBits32(as32(a) / as32(b))
	case 0x96:
		return floatBits32(min(as32(a), as32(b)))
	case 0x97:
		return floatBits32(max(as32(a), as32(b)))
	case 0x98:
		return a&0x7fffffff | b&0x80000000
	case 0x99:
		return a & 0x7fffffffffffffff
	case 0x9a:
		return a ^ 0x8000000000000000
	case 0x9b:
		return floatBits64(math.Ceil(as64(a)))
	case 0x9c:
		return floatBits64(math.Floor(as64(a)))
	case 0x9d:
		return floatBits64(math.Trunc(as64(a)))
	case 0x9e:
		return floatBits64(math.RoundToEven(as64(a)))
	case 0x9f:
		return floatBits64(math.Sqrt(as64(a)))
	case 0xa0:
		return floatBits64(as64(a) + as64(b))
	case 0xa1:
		return floatBits64(as64(a) - as64(b))
	case 0xa2:
		return floatBits64(as64(a) * as64(b))
	case 0xa3:
		return floatBits64(as64(a) / as64(b))
	case 0xa4:
		return floatBits64(min(as64(a), as64(b)))
	case 0xa5:
		return floatBits64(max(as64(a), as64(b)))
	case 0xa6:
		return a&0x7fffffffffffffff | b&0x8000000000000000
	case 0xa7:
		return uint64(uint32(a))
	case 0xa8, 0xa9:
		return trunc(float64(as32(a)), op == 0xa8, false)
	case 0xaa, 0xab:
		return trunc(as64(a), op == 0xaa, false)
	case 0xac:
		return uint64(int64(int32(a)))
	case 0xad:
		return a
	case 0xae, 0xaf:
		return trunc(float64(as32(a)), op == 0xae, true)
	case 0xb0, 0xb1:
		return trunc(as64(a), op == 0xb0, true)
	case 0xb2:
		return floatBits32(float32(int32(a)))
	case 0xb3:
		return floatBits32(float32(uint32(a)))
	case 0xb4:
		return floatBits32(float32(int64(a)))
	case 0xb5:
		return floatBits32(float32(a))
	case 0xb6:
		return floatBits32(float32(as64(a)))
	case 0xb7:
		return floatBits64(float64(int32(a)))
	case 0xb8:
		return floatBits64(float64(uint32(a)))
	case 0xb9:
		return floatBits64(float64(int64(a)))
	case 0xba:
		return floatBits64(float64(a))
	case 0xbb:
		return floatBits64(float64(as32(a)))
	case 0xbc, 0xbd, 0xbe, 0xbf:
		return a
	}
	panic(invalid)
}
