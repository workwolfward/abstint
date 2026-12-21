// for + += + ++ + %：取模的除数恒为常量 2，安全。
int main(int n) {
  int s;
  int i;
  s = 0;
  for (i = 0; i < n; i++) {
    s += 2;
    if (s % 2 == 0) {    //@ expect: safe
      s++;
    }
  }
  return s;
}
