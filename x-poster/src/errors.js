/** An error that is safe to show the caller: its message never holds a secret. */
export class PostError extends Error {
  constructor(code, message, httpStatus, extra = {}) {
    super(message);
    this.name = 'PostError';
    this.code = code;
    this.httpStatus = httpStatus;
    this.extra = extra;
  }
}

export const invalid = (message) => new PostError('invalid', message, 400);
