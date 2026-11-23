package store

import (
	"errors"
	"fmt"
)

// MaxItems is the default capacity.
const MaxItems = 100

// Store holds named values.
type Store struct {
	items map[string]string
	limit int
}

// NewStore creates a store with the given limit.
func NewStore(limit int) *Store {
	s := &Store{items: map[string]string{}}
	s.limit = limit
	return s
}

// Get returns a value or an error.
func (s *Store) Get(key string) (string, error) {
	v, ok := s.items[key]
	if !ok {
		return "", errors.New("missing")
	}
	return v, nil
}

func (s *Store) evict() {
	for k := range s.items {
		delete(s.items, k)
		break
	}
}

func helper(a, b int) int {
	c := a + b
	d := c * 2
	return d
}

func init() {
	fmt.Println("store ready")
	fmt.Println("done")
}

// Size is a one-liner.
func (s *Store) Size() int { return len(s.items) }