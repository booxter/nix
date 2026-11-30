package workspaces

import "context"

// Lock keeps a workspace intact while the media service assesses its files.
// Waiting inspections must respect the same collection budget as their reads.
type Lock struct {
	token chan struct{}
}

func NewLock() *Lock {
	return &Lock{token: make(chan struct{}, 1)}
}

func (lock *Lock) Acquire(ctx context.Context) (func(), error) {
	select {
	case lock.token <- struct{}{}:
		if err := ctx.Err(); err != nil {
			<-lock.token
			return nil, err
		}
		return func() { <-lock.token }, nil
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}
