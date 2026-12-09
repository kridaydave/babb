package fetcher

import (
	"io"
	"net/http"
)

func FetchAllSizes(client *http.Client, urls []string) ([]int, error) {
	sizes := make([]int, 0, len(urls))
	for _, u := range urls {
		resp, err := client.Get(u)
		if err != nil {
			return nil, err
		}
		defer resp.Body.Close()
		body, err := io.ReadAll(resp.Body)
		if err != nil {
			return nil, err
		}
		sizes = append(sizes, len(body))
	}
	return sizes, nil
}
