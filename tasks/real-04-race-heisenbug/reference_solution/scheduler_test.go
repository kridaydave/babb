package scheduler

import (
	"errors"
	"fmt"
	"sync"
	"sync/atomic"
	"testing"
)

func TestSingleJobSmoke(t *testing.T) {
	s := New(2)
	err := s.Submit(Job{
		Key: "job-1",
		Run: func() (string, error) { return "ok", nil },
	})
	if err != nil {
		t.Fatalf("unexpected err: %v", err)
	}
	s.Shutdown()
	res := s.Results()
	if res["job-1"].Output != "ok" {
		t.Fatalf("unexpected result: %+v", res)
	}
}

func TestConcurrentDedupAndShutdownRegression(t *testing.T) {
	s := New(8)
	var runs atomic.Int64
	var accepted atomic.Int64
	var wg sync.WaitGroup

	for g := 0; g < 16; g++ {
		wg.Add(1)
		go func(id int) {
			defer wg.Done()
			for i := 0; i < 40; i++ {
				key := fmt.Sprintf("k-%d", i%20)
				err := s.Submit(Job{
					Key: key,
					Run: func() (string, error) {
						runs.Add(1)
						return "done", nil
					},
				})
				if err == nil {
					accepted.Add(1)
				} else if !errors.Is(err, ErrDuplicate) && !errors.Is(err, ErrClosed) {
					t.Errorf("unexpected submit error: %v", err)
				}
				_ = s.Results()
			}
		}(g)
	}

	var shutWg sync.WaitGroup
	for i := 0; i < 4; i++ {
		shutWg.Add(1)
		go func() {
			defer shutWg.Done()
			s.Shutdown()
		}()
	}

	wg.Wait()
	shutWg.Wait()

	if runs.Load() != accepted.Load() {
		t.Fatalf("accepted %d jobs but ran %d", accepted.Load(), runs.Load())
	}
	if len(s.Results()) != int(accepted.Load()) {
		t.Fatalf("results len %d != accepted %d", len(s.Results()), accepted.Load())
	}
}
