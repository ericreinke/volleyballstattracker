// CloudFront Function (viewer-request, cloudfront-js-2.0) for ericreinke.com
// - Redirects /volleyballstats -> /volleyballstats/ so relative paths (vendor/...) resolve.
// - Serves index.html for any directory-style URL ending in "/".
//   (S3 REST origins with OAC don't do this on their own; DefaultRootObject only covers "/".)
function handler(event) {
  var request = event.request;
  var uri = request.uri;

  if (uri === '/volleyballstats') {
    return {
      statusCode: 301,
      statusDescription: 'Moved Permanently',
      headers: { location: { value: '/volleyballstats/' } },
    };
  }

  if (uri.endsWith('/')) {
    request.uri = uri + 'index.html';
  }
  return request;
}
