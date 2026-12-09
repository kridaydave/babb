package scheduler

import (
	"errors"
	"sync"
)

var (
	ErrDuplicate = errors.New("duplicate job key")
	ErrClosed    = errors.New("scheduler closed")
)

type Job struct {
	Key string
	Run func() (string, error)
}

type Result struct {
	Key    string
	Output string
	Err    error
}

type Scheduler struct {
	mu      sync.Mutex
	cond    *sync.Cond
	queue   []Job
	seen    map[string]struct{}
	closed  bool
	resMu   sync.RWMutex
	results map[string]Result
	wg      sync.WaitGroup
}

func New(workers int) *Scheduler {
	if workers < 1 {
		workers = 1
	}
	s := &Scheduler{
		seen:    make(map[string]struct{}),
		results: make(map[string]Result),
	}
	s.cond = sync.NewCond(&s.mu)
	for i := 0; i < workers; i++ {
		s.wg.Add(1)
		go s.worker()
	}
	return s
}

func (s *Scheduler) popJob() (Job, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for len(s.queue) == 0 && !s.closed {
		s.cond.Wait()
	}
	if len(s.queue) == 0 && s.closed {
		return Job{}, false
	}
	job := s.queue[0]
	s.queue[0] = Job{}
	s.queue = s.queue[1:]
	return job, true
}

func (s *Scheduler) worker() {
	defer s.wg.Done()
	for {
		job, ok := s.popJob()
		if !ok {
			return
		}
		out, err := job.Run()
		s.resMu.Lock()
		s.results[job.Key] = Result{Key: job.Key, Output: out, Err: err}
		s.resMu.Unlock()
	}
}

func (s *Scheduler) Submit(job Job) error {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return ErrClosed
	}
	if _, dup := s.seen[job.Key]; dup {
		s.mu.Unlock()
		return ErrDuplicate
	}
	s.seen[job.Key] = struct{}{}
	s.queue = append(s.queue, job)
	s.cond.Signal()
	s.mu.Unlock()
	return nil
}

func (s *Scheduler) Shutdown() {
	s.mu.Lock()
	if !s.closed {
		s.closed = true
		s.cond.Broadcast()
	}
	s.mu.Unlock()
	s.wg.Wait()
}

func (s *Scheduler) Results() map[string]Result {
	s.resMu.RLock()
	defer s.resMu.RUnlock()
	snap := make(map[string]Result, len(s.results))
	for k, v := range s.results {
		snap[k] = v
	}
	return snap
}
