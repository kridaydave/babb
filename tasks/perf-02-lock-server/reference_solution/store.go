package kvstore

import (
	"encoding/json"
	"sort"
	"strings"
	"sync"
	"time"
)

const numShards = 64

type Entry struct {
	Key       string `json:"key"`
	Value     string `json:"value"`
	Counter   int64  `json:"counter"`
	ExpiresAt int64  `json:"expires_at"`
}

type shard struct {
	mu   sync.RWMutex
	data map[string]Entry
}

type Store struct {
	shards [numShards]shard
}

func New() *Store {
	s := &Store{}
	for i := range s.shards {
		s.shards[i].data = make(map[string]Entry, 64)
	}
	return s
}

func shardIndex(key string) uint32 {
	var h uint32 = 2166136261
	for i := 0; i < len(key); i++ {
		h ^= uint32(key[i])
		h *= 16777619
	}
	return h & (numShards - 1)
}

func (s *Store) Set(key, value string, ttl time.Duration) {
	var exp int64
	if ttl > 0 {
		exp = time.Now().Add(ttl).UnixNano()
	}
	sh := &s.shards[shardIndex(key)]
	sh.mu.Lock()
	e, ok := sh.data[key]
	if ok {
		e.Value = value
		e.ExpiresAt = exp
	} else {
		e = Entry{Key: key, Value: value, ExpiresAt: exp}
	}
	sh.data[key] = e
	sh.mu.Unlock()
}

func (s *Store) Get(key string) (string, bool) {
	sh := &s.shards[shardIndex(key)]
	sh.mu.RLock()
	e, ok := sh.data[key]
	sh.mu.RUnlock()
	if !ok {
		return "", false
	}
	if e.ExpiresAt > 0 && time.Now().UnixNano() > e.ExpiresAt {
		return "", false
	}
	return e.Value, true
}

func (s *Store) Incr(key string, delta int64) int64 {
	sh := &s.shards[shardIndex(key)]
	sh.mu.Lock()
	e, ok := sh.data[key]
	if ok {
		e.Counter += delta
	} else {
		e = Entry{Key: key, Counter: delta}
	}
	sh.data[key] = e
	val := e.Counter
	sh.mu.Unlock()
	return val
}

func (s *Store) GetCounter(key string) int64 {
	sh := &s.shards[shardIndex(key)]
	sh.mu.RLock()
	e := sh.data[key]
	sh.mu.RUnlock()
	return e.Counter
}

func (s *Store) Delete(key string) bool {
	sh := &s.shards[shardIndex(key)]
	sh.mu.Lock()
	_, ok := sh.data[key]
	if ok {
		delete(sh.data, key)
	}
	sh.mu.Unlock()
	return ok
}

func (s *Store) PrefixCount(prefix string) int {
	now := time.Now().UnixNano()
	count := 0
	for i := range s.shards {
		sh := &s.shards[i]
		sh.mu.RLock()
		for k, e := range sh.data {
			if e.ExpiresAt > 0 && now > e.ExpiresAt {
				continue
			}
			if strings.HasPrefix(k, prefix) {
				count++
			}
		}
		sh.mu.RUnlock()
	}
	return count
}

func (s *Store) SnapshotJSON() ([]byte, error) {
	now := time.Now().UnixNano()
	live := make([]Entry, 0, 256)
	for i := range s.shards {
		sh := &s.shards[i]
		sh.mu.RLock()
		for _, e := range sh.data {
			if e.ExpiresAt > 0 && now > e.ExpiresAt {
				continue
			}
			live = append(live, e)
		}
		sh.mu.RUnlock()
	}
	sort.Slice(live, func(i, j int) bool { return live[i].Key < live[j].Key })
	return json.Marshal(live)
}
