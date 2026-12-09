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
	jobs    chan Job
	seen    map[string]bool
	results map[string]Result
	closed  bool
	wg      sync.WaitGroup
}

func New(workers int) *Scheduler {
	if workers < 1 {
		workers = 1
	}
	s := &Scheduler{
		jobs:    make(chan Job, 64),
		seen:    make(map[string]bool),
		results: make(map[string]Result),
	}
	for i := 0; i < workers; i++ {
		s.wg.Add(1)
		go s.worker()
	}
	return s
}

func (s *Scheduler) worker() {
	defer s.wg.Done()
	for job := range s.jobs {
		out, err := job.Run()
		// Bug: unsynchronized map write!
		s.results[job.Key] = Result{Key: job.Key, Output: out, Err: err}
	}
}

func (s *Scheduler) Submit(job Job) error {
	// Bug: unsynchronized read/write on closed & seen, plus race with close(s.jobs)!
	if s.closed {
		return ErrClosed
	}
	if s.seen[job.Key] {
		return ErrDuplicate
	}
	s.seen[job.Key] = true
	s.jobs <- job
	return nil
}

func (s *Scheduler) Shutdown() {
	// Bug: not idempotent, races with Submit sending to s.jobs!
	s.closed = true
	close(s.jobs)
	s.wg.Wait()
}

func (s *Scheduler) Results() map[string]Result {
	// Bug: returns live map without synchronization!
	return s.results
}
